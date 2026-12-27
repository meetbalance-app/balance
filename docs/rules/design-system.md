# Design system — audited decisions

Companion to [ADR-0017](../decisions.md). This file exists so the 2026-07 brand audit never has
to be re-run: it records what was audited, what was true of the **shipped app** rather than of the
design kit, the measured token values, and what was deferred with the trigger to revisit.

Day-to-day frontend conventions live in [frontend.md](frontend.md); this file is the _why_ and the
_numbers_. Colour measurements are OKLab ΔE ×100 with Machado–Oliveira–Fernandes (2009) CVD
simulation at severity 1.0, plus WCAG 2.x contrast. Reference surfaces: sand `#f1eee8` (light
base), card `#fefefc`, dark card `#1c160e`.

## Audit reconciliation (2026-07-25)

Six findings were raised against the kit. Re-tested against the code that ships:

| #   | Audit finding                                       | Grade | Shipped app     | What the code said                                                                                                                                                                                                                                                                             |
| --- | --------------------------------------------------- | ----- | --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Amounts in Georgia — no tabular figures             | FAIL  | **Kit only**    | Amounts are Newsreader in BOTH themes (`.num`, `.font-amount` in `frontend/src/app/globals.css`); Georgia is a 3rd-position fallback that never renders. The body face beside them is Instrument Sans (ADR-0018), and tabular figures are now asserted rather than inherited from the typeface |
| 2   | Sage on sand 4.33:1 fails AA                        | RISK  | **Real, worse** | Measured **3.67:1** on sand, 4.21:1 on card — the kit's hexes are not the app's                                                                                                                                                                                                                |
| 3   | Sage on charcoal 2.58:1                             | RISK  | **Kit only**    | Dark is Cognac Noir and contains no sage; its accent `#c67e3f` is 5.52:1 on card                                                                                                                                                                                                               |
| 4   | `expense` and `danger` are the same hue             | RISK  | **Real, worse** | Byte-identical in `frontend/src/lib/colors.ts`, `globals.css` and `frontend/tailwind.config.js`, both themes — and two shared error primitives were hardcoded to `expense`, not `danger`                                                                                                       |
| 5   | Three dark tokens missing                           | RISK  | **Kit only**    | `--c-bg-elevated` and `--c-border{,-strong,-soft}` already shipped; "lifted sage" is deliberately absent — dark is a warm amber family                                                                                                                                                         |
| 6   | Distinctiveness of the warm low-saturation identity | PASS  | **Confirmed**   | Treated as the constraint every fix had to respect                                                                                                                                                                                                                                             |

**Not audited, and the most serious problem in the product:** `income` `#5f8068` and `expense`
collapse under protanopia — indistinguishable. Measured **ΔE 1.8** at the time, against the
then-current expense `#b5786b`; expense has since been softened to `#ac7d72` and the pair now
measures **ΔE 2.7**, which is no better in practice. They remain a red/green
pair by design; see the sign rule for why that is safe. The shipped 12-slot categorical palette
was worse: every slot sat within L 0.61–0.72, producing a worst adjacent pair of **ΔE 4.8 to
normal vision** and a worst greyscale pair of **1.00:1** (two categories printed as the same
grey). Lightness clustering, not hue choice, was the root cause.

## Semantic tokens

| Token             | Light                   | Dark      | Measured             | Role                                                             |
| ----------------- | ----------------------- | --------- | -------------------- | ---------------------------------------------------------------- |
| `--c-accent`      | `#6f7f6e`               | `#c67e3f` | 3.67:1 on sand       | sage as **mark / fill / border** only                            |
| `--c-accent-text` | `#546d54`               | `#c67e3f` | **4.91:1** on sand   | sage as **text** — what `text-accent` resolves to                |
| `--c-income`      | `#5f8068`               | `#bba05f` | 4.36:1 on card       | positive amounts                                                 |
| `--c-expense`     | `#ac7d72`               | `#cf8a6a` | 3.51:1 on card       | negative amounts — **never** errors                              |
| `--c-danger`      | `#5b2d1b`               | `#8a5844` | 11.33:1 / **3.04:1** | error/destructive **fill, border, icon**                         |
| `--c-danger-fill` | `#5b2d1b`               | `#8a5844` | = `--c-danger`       | destructive button fill (see the defect list — currently unused) |
| `--c-danger-text` | `#5b2d1b`               | `#af7b6a` | 11.33:1 / **5.01:1** | error **text** — what `text-danger` resolves to                  |
| `--c-warn`        | `#71552e`               | `#f7bf7d` | 6.84:1 / 10.85:1     | warnings, over-budget                                            |
| `--c-transfer`    | `#5f8f86`               | `#8a6e4a` | 3.61:1 on card       | internal transfers                                               |
| primary button    | `--c-text-primary` fill | same      | **11.36:1** vs sand  | charcoal, not sage                                               |

Light `expense` and `warn` were softened toward Papier's chalk (C 0.080 → 0.061 and 0.086 →
0.066). `danger` was **not** softened: at L 0.35 its chroma of 0.073 — exactly Papier's ceiling,
`--c3` — reads as depth rather than noise, so it sits beside Ink Green instead of fighting it. `warn` moved _down_ to L 0.47 rather than up — that
both calms it and finally separates it from `expense`, which it had never cleared.

**Gated pairs** (`frontend/scripts/check-palette.mjs`, asserted in BOTH themes):

| Pair                      | Light         | Dark               | Floor                 |
| ------------------------- | ------------- | ------------------ | --------------------- |
| `expense` ↔ `danger`      | 27.9          | **18.7** (was 5.9) | 10                    |
| `expense` ↔ `danger-text` | 27.9          | **7.1**            | 6                     |
| `income` ↔ `warn`         | 12.4          | **13.0** (was 2.3) | 6                     |
| `expense` ↔ `warn`        | 17.0          | **15.2** (was 5.6) | 6                     |
| `income` ↔ `expense`      | 2.7 under CVD | —                  | _intentionally close_ |

The `danger-text` row carries a lower floor on purpose. The text role sits much nearer to expense
(7.1) than the fill does (18.7), because clearing AA on the dark card forced it lighter and
therefore closer. Accepted at 6 because error text and an expense amount never share a surface —
but it is the tightest gated pair in the system and the first to watch if dark is re-hued.

`income`/`expense` is the one pair deliberately **not** distance-gated: they are a red/green pair
by design and the sign glyph is what carries polarity. The gate asserts the sign gate still
exists instead, so deleting that protection fails the build.

### The dark-theme lesson

The `danger`/`expense` split shipped **light-only**: dark `danger` sat ΔE 5.9 from dark `expense`,
so in Cognac Noir an error still rendered as an ordinary expense — the exact bug the light split
had fixed. Dark `income` and `warn` were ΔE 2.3 apart, effectively identical. Both were found by
rendering the two themes side by side, not by reading the code.

The cause was assuming dark follows light. It does not: Cognac Noir is one warm family, so tokens
that separate by hue in Linnen collapse there. **This is why the gate checks both themes.** The
dark values above are scoped to correctness — the dark theme is being redesigned as a whole, and
the gate is what will protect that redesign.

**Sage is not the primary action colour.** It carries selection, links and brand. As a button fill
it was 4.21:1 against its own label and competed with the categorical sage for meaning.

## The hue vocabulary (a hard rule)

Every colour in the system must sit inside a hue range the theme already occupies. This is not a
guideline about taste — it is the rule a real defect produced, recorded below.

Measured from the shipped tokens (`frontend/src/app/globals.css` — 112 custom properties, 98 of
them colour-valued, 49 per theme), OKLCH:

| Theme                  | Hue clusters actually in use                                                                | Max chroma                                     | Mean chroma |
| ---------------------- | ------------------------------------------------------------------------------------------- | ---------------------------------------------- | ----------- |
| **Linnen** (light)     | clay/brick **34–42** · warm grounds **56–58** · sand/ochre/ink **74–95** · sage **139–165** | **0.073** (`--c-danger` 0.0733, `--c3` 0.0732) | 0.027       |
| **Cognac Noir** (dark) | one continuous warm band **39–88** (47 of 49 tokens) · green **145–150** (`--c1`, `--c2`)   | **0.119** (`--c-accent`)                       | 0.046       |

The two chroma ceilings are per-theme and different on purpose: dark needs more chroma to carry
the same perceived saturation against a near-black ground. **Neither is a target.** They are the
loudest thing that already ships, and a new colour has no business exceeding what the brand's own
accent uses.

**If a role seems to need a hue outside these ranges, stop and ask.** Do not invent a family.

Five tokens already sit outside them. They are grandfathered, not precedent:

| Token                  | Hue      | Distance to the nearest other token                                                                                                   |
| ---------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `--c-transfer` (light) | 181      | 16° above the sage cluster — a lone teal step                                                                                         |
| `--c-sky` (light)      | 257      | 75°, measured to `--c-transfer`                                                                                                       |
| `--c-violet` (light)   | 338      | 55°, measured to `--c-expense` (H 34)                                                                                                 |
| `--c1`, `--c2` (dark)  | 150, 145 | ~57° from the warm band — green survivors of the light Papier ladder in an otherwise all-amber theme, flagged provisional in the code |

Three near-white surfaces (`--c-bg-surface`, `--background-card`, `--popover`) measure H ~106,
just above the sand cluster, but at C ≈ 0.003 their hue is not perceptually meaningful. The
clusters above are therefore drawn over tokens with **C ≥ 0.01**.

### Post-mortem: the magenta delete button

**What happened.** Splitting `danger` from `expense` needed a hue that was not clay. Rather than
pick one from the vocabulary, an `alarm` family was _declared_ — and then tuned freely. Its
committed values, measured from git: light went `#7c2524` (H 25, C 0.121) → `#7a2826` (H 25,
C 0.115); dark went `#d4705c` (H 33, C 0.130) → **`#cf5975`, H 7.8 at chroma 0.151**. That last
one is the magenta delete button: eight degrees below anything else in the system and 27% above
the theme's own ceiling. Nobody held it against Papier's swatches until it rendered. It did not
look like a bug in a colour. It looked like a different application.

**Why it got that far.** Three failures compounded, and only the third is about colour:

1. A _name_ was treated as a licence. "The alarm family" sounded like a decision; it was an
   invention with no constraint attached.
2. Each tuning step was small and locally defensible. C 0.121 → 0.115 is a _reduction_; H 33 → 8
   is one nudge. The drift was only visible cumulatively, and nothing measured cumulative drift.
3. Every check that ran was **within-token** — is this readable, is it distinct from expense. No
   check asked _does this belong to this product_, because that had never been written down as a
   property a colour must have.

**What makes it structurally impossible now.** The vocabulary above is the rule, and the shipped
`danger` obeys it: `#5b2d1b` at **H 42, C 0.0733** — inside the clay cluster, and level with
Papier's own ceiling (`--c3`, C 0.0732) to three decimals rather than a third above it. A pure red
(`#ff0000`, C 0.258, H 29) is three and a half times that ceiling and in no cluster at all. That
is the colour the vocabulary exists to refuse, and it was refused three times.

**The transferable lesson:** a palette needs a _closure_ rule, not only per-colour thresholds.
Thresholds tell you whether a colour is legible. They never tell you whether it is yours.

### Dark danger: quiet fill, loud shape

Dark could not have a loud red, so the alarm is carried by shape instead of hue. The tokens split
by role (`c30e5b42`):

| Role                                | Dark value | Measured                                        | Bar                                  |
| ----------------------------------- | ---------- | ----------------------------------------------- | ------------------------------------ |
| fill / border / icon (`--c-danger`) | `#8a5844`  | **3.04:1** on card                              | 3:1 non-text — deliberately below AA |
| text (`--c-danger-text`)            | `#af7b6a`  | **5.01:1** on card, 5.21:1 on `--c-danger-soft` | AA text                              |

`tailwind.config.js` wires the split so `text-danger` resolves to the readable value while
`bg-danger` / `border-danger` / `fill-danger` keep the quiet one. Light needs no split — `#5b2d1b`
clears 11.33:1 as text — so both light tokens hold the same value and the split exists for dark.

**One correction to the rationale in the code.** `globals.css` argues that _no_ colour in the
vocabulary clears AA while staying clear of `expense`. Two things are wrong with that as written,
and both mislead in the same direction.

_Chroma cannot buy contrast._ Hold the fill's own lightness (L 0.511) and raise chroma at H 30 and
contrast **falls**: 3.13:1 → 2.93:1. Contrast is carried by lightness; a "louder" red is a lighter
one, not a more saturated one.

_Plenty of in-family colours do clear AA._ `--c-danger-text` is itself one — L 0.631, inside the
family's band, 5.01:1. A scan of H 39–88 × L 0.51–0.72 × C ≤ 0.119 finds **4509** colours clearing
4.5:1 while holding ΔE ≥ 10 from expense (the gate's own floor).

The true statement is about how much separation you insist on keeping: that same scan finds
**zero** colours clearing AA while also holding the fill's ΔE 18.7 from expense. So the binding
constraint is a _separation_ target plus the aesthetic choice to keep the fill quiet — not the
colour space. Worth stating accurately, because "impossible" stops the next person looking.

## Categorical palette — "Papier"

**Four slots**, ordered by **lightness**, tail grouped as "Other". Chosen from a paint card by
eye and measured afterwards — not generated to satisfy a threshold. That inversion matters: two
earlier rounds were generated _from_ the validator, which pushes chroma toward the 0.100 floor,
and both were rejected as looking cheap. High chroma is what cheapens sage.

| Slot          | Light                 | Dark (provisional) | L (light) | C     | Role                          |
| ------------- | --------------------- | ------------------ | --------- | ----- | ----------------------------- |
| `--c1`        | `#2b3a31` Ink Green   | `#37503c`          | 0.332     | 0.025 | AA as text (11.87:1)          |
| `--c2`        | `#5c6b5c` Sage Deep   | `#678167`          | 0.511     | 0.030 | AA as text (5.60:1)           |
| `--c3`        | `#a88c5c` Muted Ochre | `#c29a5a`          | 0.655     | 0.073 | fill / large text             |
| `--c4`        | `#d8cfbc` Pale Sand   | `#daceb6`          | 0.857     | 0.028 | **fill only** (1.53:1)        |
| `--c-neutral` | `#b3aa9a`             | `#8a7e68`          | —         | —     | the genuine "Other" aggregate |

| Measure                        | Papier     | 12-slot original |
| ------------------------------ | ---------- | ---------------- |
| Normal-vision ΔE               | **15.9**   | 4.8              |
| Print greyscale (18% dot gain) | **1.68:1** | ~1.00:1          |
| CVD ΔE                         | **13.2**   | 4.1              |
| Mean chroma                    | **0.039**  | 0.070            |
| Lightness range                | 0.33–0.86  | 0.61–0.72        |

The counter-intuitive result worth remembering: **low chroma scored better, not worse.** When
lightness carries identity, CVD simulation preserves it almost intact, so the chalkiest option
also had the most headroom. Chroma was never the cost of accessibility here.

(The print figure is the sine-curve TVI model, as the repo has always quoted it. A second equally
defensible 18% TVI curve gives 1.64 for the same palette; which one models a press better is
unresolved, so read this figure as carrying ~±0.04 — see **Measurement discipline** below.)

### The warm band is not what constrains the ladder — measured

Recorded because it has now been asserted twice that ΔE ≥ 15 is unreachable without leaving the
warm vocabulary, and both times the palette already in `main` was the counterexample. Papier is
**all-warm** — sage, ink green, ochre, pale sand, no stone and no blue — at mean chroma 0.039, and
it measures a worst adjacent pair of **15.9**.

Searched exhaustively over the light theme's warm hue bands (H 30–45 · 74–95 · 140–165 — the
_theme's_ bands; the categorical ladder itself is confined to 74–95 and 140–165, since 30–45 is the
`expense`/`danger` family and holds no slot),
L 0.33–0.87 (the band plus the shortfall the accepted exception already allows), CVD ≥ 8, three of
four fills ≥ 3:1 — the best achievable worst-neighbour ΔE:

| Chroma ceiling                        | Best achievable worst-neighbour ΔE |
| ------------------------------------- | ---------------------------------- |
| C ≤ 0.040 — Papier's own mean         | **17.97**                          |
| C ≤ 0.073 — Linnen's measured ceiling | **21.09**                          |
| C ≤ 0.120                             | **27.19**                          |

**What actually binds is the lightness budget, not the hue band.** ΔE between two low-chroma warm
tones is almost entirely ΔL, so the ladder's worst pair is decided by how evenly the span is
divided:

| Ladder                          | L rungs                       | Steps                     | Span      | Worst normal ΔE |
| ------------------------------- | ----------------------------- | ------------------------- | --------- | --------------- |
| Papier (shipped, warm)          | 0.332 / 0.511 / 0.655 / 0.857 | 0.179 / 0.144 / 0.202     | **0.525** | 15.9            |
| a rejected round (warm)         | 0.415 / 0.545 / 0.656 / 0.809 | 0.130 / **0.111** / 0.153 | 0.394     | 12.4            |
| a rejected round (stone `--c3`) | 0.383 / 0.545 / 0.646 / 0.809 | 0.162 / **0.101** / 0.163 | 0.426     | 16.5            |

An even four-step ladder across L 0.33–0.87 spends 0.180 per rung — **ΔE 18.0 from lightness
alone**, before hue contributes anything. A round that lands at 12.4 has not run out of warm
colours; it has spent 0.394 of the 0.54 available and given one pair 0.111 of it.

Two second-order facts from the same sweep, worth keeping:

- **Adjacent warm hues are poor value at c2→c3.** Clay (H 44) → gold (H 79) contributes only 5.4 of
  chroma-plane distance at C ≈ 0.09, while sage (H 145) → ochre (H 80) contributes 6.6 at _lower_
  chroma. Two neighbouring warm hues buy almost nothing, so lightness has to do all of it.
- **Dot gain crushes the shadow end, so depth trades against print.** Dropping `--c1` to L 0.33
  buys normal-vision ΔE and _costs_ print separation on the first pair (≈ 1.50 against Papier's
  1.64). The two floors pull in opposite directions at the dark end; neither is free.

**Consequence: a ladder below the floor is a re-step, not grounds for an exception.** ADR-0017
decision 8 keeps the exception count at three, and this measurement is why a fourth was not opened.

### Identity beyond four: tone × texture

The taxonomy has eight spend top-levels and users add their own, so identity is carried by
**tone × texture** — four tones × three textures (solid / hatch / stipple) = twelve stable
combinations, with no fifth hue. `getCategoryTexture()` in `frontend/src/lib/colors.ts` is
deterministic on the category id, so a category keeps its pairing forever; unmapped
(user-created) categories hash across all twelve rather than collapsing into one grey or one
hatch. The flat neutral is reserved for the genuine "Overig" aggregate.

**Degrade gracefully.** Textures belong on donuts, pies and other large fills where hatching
reads. On thin bars, sparklines and small marks, fall back to tone alone plus a direct label —
a pattern on a 3px bar is noise. `CategoryTextureDefs` / `categoryFill` in
`frontend/src/components/charts/category-texture.tsx` implement this. Note it is a **convention,
not a gate**: nothing enforces a size threshold, so a call site that textures a 3px bar will pass
every check.

#### Texture does not relieve the tone floor — it tightens it

Stated the wrong way round for as long as the channel has existed, including in the palette brief.
The correct statement, measured from the patterns `category-texture.tsx` actually emits:

| Texture | What is emitted                                | Effective tone coverage | Adjacent-pair ΔE, as % of solid |
| ------- | ---------------------------------------------- | ----------------------- | ------------------------------- |
| solid   | the tone                                       | 100%                    | 100%                            |
| hatch   | a 34%-alpha rect + a 1.7/5-wide full-tone line | **56.4%**               | **53%**                         |
| stipple | a 22%-alpha rect + an r 1.2 dot on a 5×5 tile  | **36.1%**               | **33%**                         |

A pattern is mostly **ground**. Two slots carrying the _same_ texture are therefore pulled toward
the paper and toward each other: a ladder at ΔE 15 renders as ΔE 5.0 between two stippled
neighbours, and 8.4 between two hatched ones. Texture adds an identity channel between _different_
textures; between the same texture it **shrinks** the very separation the ladder floor exists to
guarantee. This is not a rare corner — the curated map spreads 26 categories over all twelve
tone×texture combinations by design, which yields **45 same-texture adjacent-tone pairs** among the
built-in categories alone.

So the texture channel is a reason to hold the ladder floor **up**, not an argument for lowering
it. Any future proposal to trade ΔE against "we have texture now" is answered here.

#### Capacity: twelve combinations are not twelve identities

Following that measurement to its end. Compositing every tone at every coverage against the chart
surface and measuring all 66 pairs, the worst is **ΔE 1.9** — `--c4` solid against `--c3` stipple,
two different categories rendering as one colour. The weakest pairs are not even the same-texture
ones; they are _different tone and different texture_, which is the tell: **texture and tone move
along the same axis.** A pattern is part ground, so texturing a mark lightens it, and lightness is
what the ladder already spends. The channels are not orthogonal.

Best achievable minimum separation, choosing N of the twelve:

| Identities  | 4    | 5    | 6   | 8   | 12      |
| ----------- | ---- | ---- | --- | --- | ------- |
| best min ΔE | 17.9 | 14.3 | 9.7 | 7.1 | **1.9** |

### The structural dilemma, and why no pattern design escapes it

> **A texture whose mean DIFFERS from its tone collides with the ladder. A texture whose mean
> MATCHES its tone is invisible to any mean-based metric.**

That is the whole constraint, and it is not an artefact of the current pattern. The obvious repair
— draw the pattern as a _darker line inside the tone_ instead of as translucent ground — was
measured rather than assumed, because it looks like it should work and half of it does.

It was first written up here as "does not restore capacity, because `c1/hatch` then sits ΔE 1.1
from `c1/stipple`." That reasoning was wrong in its step: hatch and stipple becoming
interchangeable collapses the texture channel from three states to **two**, it does not abolish it.
The right comparison is four tones × textured/untextured = **8 combinations**, against the 6 of 12
usable today. Measured across darkening levels, best at 55%:

|                                  | usable @ ΔE 6 | usable @ ΔE 8 | usable @ ΔE 10 | worst pair |
| -------------------------------- | ------------- | ------------- | -------------- | ---------- |
| current, translucent (12 combos) | 8             | **6**         | 5              | 1.9        |
| neutral, darkened ink (8 combos) | 7             | **6**         | 5              | 4.1        |

**Equal capacity — 6 either way, not 8 against 6.** What binds is that the deepest rung cannot be
darkened away from itself: `c1/plain` ↔ `c1/tex` is only 4.1 even at 55%, because `--c1` is already
at L 0.33. So the honest verdict is a _wash on capacity_, and a clear win on three other axes:

- **print** — a 3.2:1 line-to-field ratio, a pattern that genuinely survives greyscale
- **tone recall** — `c3` textured renders `#89724b`, still recognisably ochre, where the current
  scheme drifts it to `#ccbc9f`, a pale sand that is no longer its own colour
- **the legend chip** — a flat chip beside a textured mark would be ΔE 4.1–12.3 out instead of
  14.9–43.6, so the pairing (defect 18) stops being load-bearing

Worth proposing on those grounds. Not worth proposing as a capacity fix, which is what the first
version of this paragraph implied.

### Texture is a SIZE-DEPENDENT channel

The conclusion that survives all of the above. Texture carries **real identity on a 40px wedge**,
where the pattern resolves and ΔE-of-the-mean understates it badly, and **no identity at all on an
8px chip**, where the mean is the only thing that survives. Both statements are true at once, which
is why a single number was never going to describe the channel.

Consequences worth holding on to:

- Judge texture by the **size of the mark it lands on**, not by a global ΔE. The existing "degrade
  gracefully" convention already said this; what was missing was that the capacity claim beside it
  had never been measured.
- A legend chip is in the small regime, so it keys by **tone**, and its tone must be the tone the
  mark actually renders — which is what `CategorySwatch` now guarantees.
- Never spend texture as though it were a fifth hue. It is not a substitute for a tone step; it is
  a second reading of the same one.

`check-palette.mjs` asserts the **capacity** — at least six combinations mutually separable at
ΔE 8 — rather than a per-pair floor, which would sit permanently red at 1.9 and be learned-around.
It derives the coverages from `category-texture.tsx`'s own geometry constants rather than keeping a
copy, so retuning a pattern re-measures instead of silently invalidating the check, and it prints
the whole curve on every run so the overstatement cannot return.

**Re-assignment was measured and declined.** Moving the eight spend top-levels to the best
available eight-subset raises the worst in-donut pair from 5.6 only to 5.8 with tone indices held
(tones are stored in `categories.color`, so moving them needs a migration), or to 6.8 with one.
Neither is perceptible; the constraint is capacity, not assignment. It is worth revisiting only if
the gate reports the optimum has moved — which it will, once the incoming surfaces change the
composites.

#### The legend pairing is broken for textured slots

Found while measuring the above, and it is independent of which palette ships — all three candidate
ladders score identically. `report-tab-categories.tsx` fills the **wedge** through `categoryFill`
(textured) and draws the legend chip beside it with `background: color` — the **flat tone**. The
reader is asked to match a hatched or stippled wedge against a solid chip.

Because the texture displaces the rendered colour by more than the whole ladder step, **6 of the 12
wedge renderings land closer to a different category's chip than to their own**. Worst case on
Papier: a stippled `--c3` wedge renders `#ded2be`, which is ΔE **1.2** from the `--c4` chip and ΔE
**21.8** from its own.

| Slot             | Hatch displaces its own tone by | Stipple displaces by |
| ---------------- | ------------------------------- | -------------------- |
| `--c1` `#2b3a31` | ΔE 30.6                         | ΔE 43.6              |
| `--c2` `#5c6b5c` | ΔE 21.6                         | ΔE 31.3              |
| `--c3` `#a88c5c` | ΔE 14.9                         | ΔE 21.8              |
| `--c4` `#d8cfbc` | ΔE 5.6                          | ΔE 8.5               |

What kept it from being a total loss is that the legend is a **name list in wedge order**, not a
pure colour key: the donut runs clockwise from 12 o'clock over the same sorted array the list
renders, so position and name carried the identity while the colour pointed elsewhere.

**Closed** by `CategorySwatch` (defect 18): the chip is now an SVG rect filled through the same
`categoryFill` as the mark, so chip and mark composite to the same mean _by construction_ rather
than by two call sites agreeing. That is why it works at 8px, where the hatch is far too small to
read as a pattern — the fix restores the mean colour, not the pattern. The general form is worth
keeping: **when two surfaces must match, share the function that paints them**, because any repair
that re-derives the second one is a mirror waiting to drift.

**The mapping is dual-sourced.** `frontend/src/lib/colors.ts` is the frontend copy and
`backend/app/services/category_palette.py` the backend mirror — same tones, same assignment map,
same hash, because a stored `categories.color` must agree with what the frontend computes for the
same id. `backend/tests/test_category_palette.py` parses the TypeScript and fails the build on
drift. Stored colours were migrated off their Tailwind defaults by
`backend/alembic/versions/20260725_recolor_categories.py` (preview:
`uv run python -m scripts.recolor_categories`), because ~30 UI sites read `category.color`
directly instead of resolving a tone.

**The ten American categories hold fixed pairs too (#2132, her rule of 5 October 2026).** The
regional set in `app/data/shipped_categories.py` sits in the assignment map beside the other 38,
computed once and never derived at draw time, so a category added later moves none of them. Her
rule: the tone of the family's head and the first texture free in the family; when the head's tone
is full, down the ladder `--c2` → `--c3` → `--c4` → `--c1` to the first free pair. At most three
categories share a pair across the app, but **the family wins over that ceiling**: two neighbours
alike read as one area in the pie and the stacked bar, which is worse than a fourth on a pair
elsewhere. Only when nothing is free in the family would the family give way (the pair of the member
furthest from it in the list, reported to her to draw); no row needed that. Transfers is one family
with Internal transfer on `--c-transfer`. The accent of Savings is no ladder tone, so the ceiling
does not count there. The last column is the category's rank on its pair, so a fourth stays visible:

| Category                 | Family                | Tone           | Texture | Rank on the pair                                   |
| ------------------------ | --------------------- | -------------- | ------- | -------------------------------------------------- |
| Transfers                | Internal transfer     | `--c-transfer` | hatch   | 1st                                                |
| Credit card payment      | Internal transfer     | `--c-transfer` | stipple | 1st                                                |
| Card interest & fees     | Fixed costs           | `--c3`         | hatch   | 3rd                                                |
| Car payment              | Fixed costs           | `--c4`         | stipple | 3rd                                                |
| Student loan             | Fixed costs           | `--c1`         | solid   | **4th** — Fixed costs had no pair free under three |
| Sales tax                | Fixed costs           | `--c1`         | hatch   | **4th** — as Student loan                          |
| Property tax             | Housing               | `--c4`         | solid   | 3rd                                                |
| Tips                     | Food & drinks         | `--c4`         | hatch   | 3rd                                                |
| Retirement (401(k), IRA) | Savings & Investments | accent         | hatch   | 1st                                                |
| Health savings (HSA)     | Savings & Investments | accent         | stipple | 1st                                                |

The eight without a conflict are the values she confirmed on the first table. A re-walk in creation
order would now put Property tax on `--c3` solid and Tips on `--c3` stipple, because Student loan
and Sales tax left `--c3`; that is not done, since the rule is computed once and then fixed.
`test_category_palette.py` holds all of it: every regional row has a stored pair, the ten carry these
values, no two members of one family share a pair (in the shipped tree and in the American one), and
a fourth on a pair is allowed for Student loan and Sales tax alone, by name, each on the first pair
its family left free.

### Colour by entity, never by position

A series' colour must be a function of **what it is**, not where it sits in an array.
`palette[index % palette.length]` fails twice over: with four tones any chart of more than four
series repeats a colour, and changing a period or a filter repaints every survivor — so two
reports of the same data stop being comparable.

The stable key is `category_id` where the dataset carries one, otherwise the series label, which
covers merchant / account / metric series too.
`frontend/src/components/reports/builder/series-identity.ts` resolves it, and **which channel the
chart actually draws decides which function to call**:

| Channel                         | Function                 | Separates                        |
| ------------------------------- | ------------------------ | -------------------------------- |
| Large fills — pie, donut        | `assignSeriesIdentities` | tone **and** texture — 12 series |
| Strokes, areas, legend swatches | `assignSeriesColors`     | tone only — 4 series             |
| A series drawn on its own       | `seriesColor`            | nothing; single-key convenience  |

Picking the wrong one is a live bug, not a style nit: a pattern cannot render on a 2px stroke, so
two series that differ _only_ in texture are one series to the eye. `assets` and `liabilities`
both hash to Pale Sand, and a net-worth widget drew them identically until the colour-only
variant existed.

Assignment is a function of the **set** of keys, not their order, so re-sorting a chart never
repaints it. A key whose canonical slot is taken is displaced to the first free one; that is the
honest limit of a finite pool, and it is preferable to silently drawing two series alike.

### Cap the series count, and show the cap

The report-builder print document caps a ring at **the reader's segment count plus one "Other"**
(her §20: top 5, 8 or all, five by default); the mobile report screens cap at six by hand in
`mobile/screens/mobile-reports.tsx`. It reuses the existing
`categoryChart.other` key rather than adding a locale string. The tail is **aggregated into a real
slice**, not drawn-and-omitted: a legend that says "+3 more" over a chart that drew nine wedges
describes something the reader cannot see. The aggregate carries the flat neutral, never a tone,
and is deliberately not drillable — it has no single row behind it.

### Direct labelling

With four tones, labelling is what makes the count sufficient rather than tight.

| Chart                | Plan                                                     |
| -------------------- | -------------------------------------------------------- |
| Horizontal bar       | legend dropped — the name is already on the axis         |
| Line / area          | label at the line end                                    |
| Treemap              | label inside the rectangle                               |
| Donut / pie          | top 3–4 labelled in place; the tail keeps the legend     |
| Stacked bar          | largest segment only; fixed stack order carries the rest |
| Sparkline / thin bar | none needed — single series, the title names it          |

**That column says "Plan" and it means it.** Audited 2026-07-27: of the eleven files that mount a
Recharts surface, none renders an in-place label on a categorical mark — no `LabelList` on a wedge,
bar or line end anywhere in the categorical path. What ships instead is the **legend**: an adjacent
swatch-and-name list, in the same sorted order as the marks, and the table view beneath it.

The distinction matters because the gate's own note offers three relief channels — "legend + direct
labels or the table view" — and only two of the three exist. So the sub-3:1 note that Pale Sand
carries **is** discharged, by the legend and the table, not by direct labelling. Anything that
leans specifically on labels-in-place is leaning on something unbuilt: read the row above about the
legend chip before assuming the legend covers a textured mark, because for those it carries the
name and the order, not the colour.

### Scope: a categorical slot is held to the LABEL, not to 3:1

Recorded 2026-07-27 after measuring the ladder against every ground rather than against the card.

**The finding.** `--c3` `#a88c5c` clears 3:1 only on the card. Against the other grounds it runs
**2.50–2.91**, and `--c4` runs 1.21–1.53. This is not new and not caused by the incoming palette —
it is true of what ships today — and the gate never saw it because its single contrast check
measures `--c-bg-surface`, the most generous ground in the set. It is also not theoretical: the
report print document puts its pie shell on `bg-bg-tint`, where `--c3` measures **2.91**.

**The resolution is a scope definition, not an exception.** WCAG's 3:1 non-text bar applies to
graphical objects that convey meaning **with no textual alternative**. A categorical slot in a
donut with a label or legend beside it _has_ one — the name is the identification channel and the
fill is a secondary cue. So the applicable requirement for a ladder slot is the **label**, and the
3:1 fill bar does not apply to it.

This is narrow on purpose. It covers `--c1..--c4` and `--c-neutral` **only**, and only where a name
is present. Every other fill — semantic tokens, borders, icons, controls — is held to 3:1 against
the worst ground it renders on, with no relief.

**Net effect: two standing exceptions become zero.** The old arrangement carried light `--c4`
(1.53:1) and dark `--c1` (2.03:1) as "direct-labelling exceptions" — recorded, unbounded, and
enforced by nothing. Defining the scope removes both, _provided_ the label is guaranteed. That
condition is what `frontend/scripts/check-category-labelling.mjs` exists to hold: any file painting
with the ladder that draws marks must show a name for them. It recognises the four shapes that
actually ship, because a gate recognising only `<Legend>` would report three false failures:

| #   | Shape                               | Example                                               |
| --- | ----------------------------------- | ----------------------------------------------------- |
| 1   | a recharts `<Legend>`               | `report-print-document`                               |
| 2   | `LabelList` / `label=` on the mark  | `assistant-chat-panel`                                |
| 3   | hand-drawn `<text>` beside the mark | `cashflow-waterfall`, until it became HTML spans      |
| 4   | a sibling swatch + name list        | `report-print-document` — why `CategorySwatch` exists |

Three surfaces qualify today and all three name their marks, so the gate arms green. One caution
learned while building it: an earlier version keyed "draws marks" on recharts alone and **silently
skipped** `cashflow-waterfall`, which at the time hand-rolled its bars as `<rect>` — reporting "all
surfaces named" while one was never examined. A gate that skips is worse than a gate that fails.
(Since her v4.29 stems the card draws `<span>`/`<i>` and no ladder word, so the gate does not see
it at all; its posts are named on the axis row, and since 14 September they carry the **family**
colour, not the ladder — see "Category families" below.)

**What this does not license.** The ladder is not free to drift darker on the assumption that a
label will save it. The lightness band, the ΔE floors and the CVD floor all still bind, and they
are what keep the slots separable _from each other_; this scope decides only which contrast bar
applies against the _ground_.

### The documented exceptions

Papier deviates from two dataviz checks. Both are explicit allowlist entries in
`frontend/scripts/check-palette.mjs` with their reasoning inline and a `maxShortfall` bound, so
**the gate passes and prints the deviation on every run** — rather than sitting permanently red,
which is a check people learn to ignore.

- **Chroma floor (0.100).** Papier is at mean 0.039. The floor exists so _hue_ can do identity
  work; here hue explicitly is not doing that job and lightness is.
- **Lightness band** — per theme: light 0.43–0.77, dark 0.48–0.67. Papier deliberately exceeds it
  at both ends — that is what
  makes it read as expensive rather than muddy. The deep step is _more_ visible than the band
  requires (11.87:1), so the rationale does not apply downward; the pale step is the documented
  relief case, fill-only with direct labelling carrying identity.

## The heat ramp — two constraints

Both found by measuring the incoming theme rather than by looking at it, and both are design
constraints rather than token values, so they live here rather than in a token table.

**1 · "No data" must leave the colour dimension entirely.** An empty cell painted with a surface
sits ΔE **1.5** (light) / **0.4** (dark) from `--h1`, the ramp's lowest step — while `h1 ↔ h2` is
4.5 / 7.1. So an absent month reads as a _low_ month, which is a different and worse claim than
"nothing here". No ground fixes it: the best alternative separates by 5.8 / 6.5, still around one
ramp step, and `--h1` cannot move without colliding with `--h2`.

The repair is therefore not a colour. **Draw no fill and let the grid hairline carry the cell** —
absence of a body, not a value. If a positive marker is wanted, one centred 2px dot in
`--c-text-subtle`. Explicitly **not** the "Other" hatch: the texture channel is already
oversubscribed (see the capacity measurement above), and borrowing it here would make "no data"
compete with a category identity.

**2 · No text inside heat cells.** `--c-text-primary` measures **3.47:1** (light) and **3.03:1**
(dark) on `--h5`, the densest step — under AA, and under the 3:1 mark bar in dark. A ramp is built
to span lightness, so _some_ step will always fail type; that is inherent, not a tuning error. Put
the value in a tooltip, an axis, or a table row beside the ribbon. If a figure must sit on a cell,
it needs its own opaque chip, and that chip is a new role with its own contrast budget.

## Category families — ten tokens beside a name (designer, 2026-09-14)

Her zending of 14 September 2026: _"Categorieën krijgen een kleur: één per familie, en een kind
erft van zijn ouder."_ Ten tokens, `--cat-*`, light and dark, one per family of hers, delivered as
values and never re-derived. Two families came later and each draws one of the ten (B4, below):

| Family            | Token           | Light     | Dark      | Heads and children (the seeded tree)                                                         |
| ----------------- | --------------- | --------- | --------- | -------------------------------------------------------------------------------------------- |
| Wonen             | `--cat-wonen`   | `#5F7080` | `#8FA3B5` | `cat_wonen`; home, housing, energy, renovation, construction deposit                         |
| Vaste lasten      | `--cat-vast`    | `#3C5A4E` | `#7FA394` | `cat_fixed_costs`; insurance, telecom, subscriptions, other fixed, tax, loans, charity       |
| Boodschappen      | `--cat-bood`    | `#5E8A6A` | `#8DBB9A` | `cat_groceries`                                                                              |
| Eten & drinken    | `--cat-eten`    | `#B8654F` | `#D69279` | `cat_dining`                                                                                 |
| Shoppen           | `--cat-shop`    | `#A66A78` | `#C9929E` | `cat_shopping`; clothing, gifts                                                              |
| Vrije tijd        | `--cat-vrij`    | `#B8934A` | `#D2B06E` | `cat_entertainment`; travel, sport, other entertainment, education                           |
| Vervoer           | `--cat-vervoer` | `#55688F` | `#8F9DC7` | `cat_transport`                                                                              |
| Gezondheid        | `--cat-gezond`  | `#4F8A80` | `#86B7AE` | `cat_health`; personal care                                                                  |
| Inkomsten         | `--cat-inkomen` | `#2F6B4F` | `#84A992` | `cat_income`; salary, other income, one-off income                                           |
| Sparen & Beleggen | `--cat-sparen`  | `#7A6485` | `#A897B8` | `cat_savings`                                                                                |
| Kinderen          | `--cat-vrij`    | `#B8934A` | `#D2B06E` | `cat_children`; childcare — a family of its own on Vrije tijd's tint (2026-09-24)            |
| Huisdieren        | `--cat-eten`    | `#B8654F` | `#D69279` | `cat_pets` — a family of its own on Eten & drinken's tint (2026-09-24)                       |

**Kinderen and Huisdieren (her answer B4, 2026-09-24).** Each is its own family, and each takes one
of the ten tokens — no eleventh colour. Her rule: the least-used tint, ties broken by the largest
ΔE from the families directly above and below in the default tree; Huisdieren then picks from what
is left the same way; reuse is allowed, because the name carries the identity (R2). Counted per
family (as her 22 September rule was applied) all ten tie at one, so ΔE decides alone. The tree
is the one Settings shows — heads by their Dutch name, a head without a family skipped: Kinderen
sits between Inkomsten and Shoppen, Huisdieren between Gezondheid and Inkomsten. "Farthest" is the
larger of the two nearest distances (OKLab ×100, the palette check's ΔE): Kinderen → Vrije tijd
(14.6 light, 11.8 dark), Huisdieren → Eten & drinken (16.9 light, 12.5 dark). Both themes choose
the same pair; the choice and the reading of her rule went back to her in the next shipment.
`lib/category-family.ts` holds the family (`kinderen`, `huisdieren`) and the tint apart.

**The rule, and where it reaches.** A family colour goes only where a category _already_ carried a
colour or a dot **beside its own name** — her words: _"overal waar een categorie nú al een kleur of
een stip naast zijn naam draagt — Geldstroom voorop"_. Six places carried one: Geldstroom's stems
and heads (head = the token with the hairline, stem = the token mixed with 35% `--c-bg-surface`,
_"zodat de kop het punt blijft"_), the transaction row's category mark, the picker's 7px squares
(they stood on `--h5`, one tone for every head), the KPI's excluded-categories dot, the transactions
filter list and its chips, and the salary cycle's category dots. All six read
`lib/category-family.ts`, which hands back **CSS** (`rgb(var(--cat-<token>))`, the family's token or the one it borrows), never a hex — the
token flips with the theme and no mirror can drift.

**What is not a category takes no colour.** Overig, the roll-up and Uncategorised keep
`--c-neutral`; an internal transfer keeps `--c-transfer`. Both tokens predate the families and
neither moved. Uncategorised used to hash the muted ink onto a ladder tone in the row's cell, so
"no category" wore a colour; it draws the neutral now.

**The tree wins over the table.** Family = the parent's family when there is a parent, the
category's own otherwise — one hop, because the server allows one level. `cat_subscriptions` is
Vaste lasten on a fresh install and in the demo, because it hangs there; moved under Vrije tijd,
it draws Vrije tijd. A user-made head has no family and draws the neutral: her _"er komt geen elfde
kleur bij zonder dat de tabel meegroeit"_, and a question put to her. So is `cat_cash` (Geldopname):
a seeded head her table does not name, neutral by her ruling of 19 September.

**This is a second channel, not a fifth slot.** ADR-0017's ladder (`--c1..--c4` × texture) keeps
every shape _without_ a name beside it — a wedge, a stacked bar, a legend chip that keys to one —
and R2 is unchanged: colour only where the name stands on the same line. On exactly those places
the colour now carries the **name** instead of a rung of the heat ramp. The report tabs, the
builder and the PDF, the phone's donut and the copilot's breakdown stay on the ladder; they are one
decision, listed for her, because a legend chip cannot take a family while its wedge keeps a tone.
Also left where they are, by her "niet": the Geldstroom drawer's income/savings split, the budget
rows' scenario stripe, the Terugkerend avatar ring, and the settings colour editor — which was
already inert on the desktop (`getCategoryColor` ignores the stored hex whenever an id is present)
and whose meaning under families is hers to decide.

**Measured, and where her note and the card disagree.** Dark: all ten clear 3:1 on the card
(5.5–7.4). Light: nine of ten clear it; bronze (`--cat-vrij`) measures **2.64:1 on the card**, 2.72
on the overlay and 2.44 on the armed picker row — her note says 2.9, which reproduces only against
pure white. She gives it the hairline, the relief `--c4` and `--alloc-4` already take, and every
family mark carries the shared hairline constant (`ui/category-mark.tsx`); `check-palette.mjs` holds the ten as a recorded
exception pinned to that pair. Her stem formula in the drawing mixed against `#FCFAF6`, the card's
_old_ ground; the build follows her text (`--c-bg-surface`), which in dark is not the card
(`#151A20` against `#1E262D`). Printed, not floored: the ten sit close under colour blindness
(deutan wonen↔sparen ΔE 0.7) and near some semantic tokens (dark inkomen **is** dark `--c-income`;
dark vrij is 2.7 from `--c-warn`) — a family mark stands beside its name, which is the identity
channel (the label scope above), and those are her values. Three hues (slate, steel, plum) sit
outside the warm vocabulary of decision 7; the amendment to ADR-0017 records that the designer
widened it for this series only.

Two things her note describes that the running app does not have, reported to her rather than
built: the row's mark is an **11px icon**, not a 7px dot (the family colour went on the icon; no
new dot, her own "geen nieuwe stippen"), and the dark tone that singled out the post Geldstroom's
headline names has no place once every post carries its family — the sentence already names it.

**Her answers of 19 September 2026** (`ANTWOORD-vijf-stukken-19-september.md`, pieces 1–4), and
what each did to the tree. Bronze 2.64 stands (the measurement won; the exception stays pinned).
The stem mixes with `--c-card-bg`, the ground it lies on. Icon, no dot. The dark post is gone.
Colour blindness: nothing — and dark `--cat-inkomen` = dark `--c-income` is **a coincidence, not a
collision**, two names for one concept, held as a **pinned coincidence** in `check-palette.mjs`
(its family-coincidences list): if one side moves, both move or she rules again. The three hues outside
the warm vocabulary are her widening for this series only. Geldopname stays neutral (a movement,
not a spending area); a user-made head stays neutral and gets **no family picker** — colour comes
from the family, the family from the tree, and a colour that can contradict its place is a
preference, not information. The charts stay on the ladder, everywhere, as one decision (a wedge
has no name on its line). The settings colour editor is gone (it left with #1137) and is not
replaced; `categories.color` stays in the database, and the phone shell still reads it —
reported at that delivery (#1237), since the phone is its own design. On the desktop the column
has no reader left either (#1237, desktop half, 21 September 2026): the two report tabs passed the
stored hex to `getCategoryColor`, which only ever consults it for a row without an id — dead at
six sites — and passed the id alone from then on; the tabs stayed on the ladder, her R3. The
tabs left with the Reports page when Insights replaced it (her brief of 25 September 2026), and
`report-tabs-colour-rule.test.tsx`, which pinned them, went with them.

**The second and third income green** (`--c-income-2`, `--c-income-3`) got their names from her on
19 September: light `#3D6B54` / `#6B8F76` are the app's own values, unchanged; dark `#6B8C7B` is
her second step (4.13:1 on the card `#1E262D`), and the third is **`#607D6F` since her answer of
20 September** (3.40:1 on the card, 3.85:1 on the page) — her first step, `#577264`, measured
2.92:1 here, under the 3:1 fill floor, and "jullie meting wint". The series toward the card reads
7.00 · 4.13 · 3.40. Her rule, kept in the token's comment: in dark the third step is fill only;
should it ever carry text, 4.5:1 applies and `--c-income-2` is the boundary. The transaction map's
marker (light and dark, on the map tiles) reads the mirror in `lib/colors.ts`. The marker — the one
off-palette literal the gate held as a dated question — fills `--c-income-3` **full** now, stroke
`--c-income`; the 90% opacity went ("a fourth value nobody can retell"), and
`check-off-palette.mjs` holds no exception any more.

## The stone — Vermogen's ground (owner, 2026-09-13)

One dark card on the linen board, and only one: Vermogen. Chosen by the owner on a colour canvas
that set the current dashboard beside two directions ("Aquarel" — colour in the ground; "Inktsteen"
— colour as a single anchor); he took the anchor and took it for this card alone, so the board stays
calm and one deep field holds it. The designer's board draws the card on the linen; this is a
recorded deviation from it, the owner's, and a `BEWUST` verdict in `frontend/harness/design/verdicts.mjs`
names it so `design:audit` reports the card's colours as decided rather than as drift.

**How it is built.** `.card-stone` (`frontend/src/app/globals.css`) restyles no child: it re-declares
the tokens the children already read — `--c-text-primary`, `--c-text-muted`, `--c-bg-elevated`,
`--c-border-soft`, the delta badge's `--c-income`/`--c-expense` pair and their soft grounds, the
skeleton, the empty state's pill — so `text-text-primary` inside the stone _is_ linen and
`bg-bg-elevated` _is_ the lift, and `kpi-hero.tsx` changes one class name. `.card` reads
`--c-card-bg` and `--card-line` from the element, so the ground follows the same way, and so does
`--card-ground`, which a sticky element inside a card reads. The tokens carry the `--c-stone-*`
prefix and are chrome-only for `check-paper-tokens.mjs`: no sheet draws them.

| Token                 | Value     | Role                                         | On the stone |
| --------------------- | --------- | -------------------------------------------- | ------------ |
| `--c-stone-bg`        | `#2B3A31` | the ground — Papier's Ink Green, `--c1`      | —            |
| `--c-stone-ink`       | `#F3F0E9` | the figure — the page's linen as ink         | 10.5:1       |
| `--c-stone-muted`     | `#A9C2A3` | label, the line, the chip's icon (sage 140°) | 6.2:1        |
| `--c-stone-soft`      | `#DCE7D8` | the badge's ink, secondary text              | 9.4:1        |
| `--c-stone-lift`      | `#3F4E45` | the chip's and the badge's ground            | 1.4:1 (fill) |
| `--c-stone-line`      | `#4A5C50` | hairlines inside, the area under the line    | 1.7:1 (fill) |
| `--c-stone-warm`      | `#DEA48F` | a negative delta's ink (clay, 41°)           | 5.6:1        |
| `--c-stone-warm-soft` | `#523630` | its ground                                   | —            |

Every hue sits inside the vocabulary above (sage 137–140°, clay 41°); the loudest is the warm one at
C 0.075, under the shipped `--c-expense`.

**Light only, on purpose.** The rule is `html:not(.dark) .card-stone`. The dark theme is the
designer's and is measured unchanged by this card; what the stone becomes on a dark board is hers to
draw, not a derivation.

## The masthead and the insight mark — Insights (designer v4.12, 2026-09-25)

Seven tokens from her `tokens-aanvulling-v4.12-insights.css` (brief §13), for one page: the dark
field at the top of Insights, and the ochre that marks the month being read. Added by hand beside
the stone — `import-design-tokens.mjs` never adds a token — as `r g b` triplets in `:root` and in
`.dark`, with `--c-masthead-line` a literal rgba like `--hair`. The masthead is chrome: its six
triplets are in the chrome-only set of `check-paper-tokens.mjs`, because no sheet draws them.
Tailwind names them `masthead`, `masthead-text`, `masthead-muted`, `masthead-accent`,
`insight-mark` and `insight-mark-soft`; the rgba line has no utility.

| Token | Light | Dark (hers) | Role | Contrast, light / dark |
|---|---|---|---|---|
| `--c-masthead` | `#2B3A31` (= `--c1`) | `#1B2520` | the field | 10.53 / **1.19** against the page |
| `--c-masthead-text` | `#F4F0E9` | `#DCD8CC` | the second sentence, the three figures | 10.55 / 11.06 on the field |
| `--c-masthead-muted` | `#B9BCAE` | `#A39C8D` | labels, the deltas, _vergeleken met_ | 6.20 / 5.78 on the field |
| `--c-masthead-accent` | `#DCC48A` | `#D5B978` | the italic first sentence | 7.02 / 8.29 on the field |
| `--c-masthead-line` | `rgba(244, 240, 233, 0.16)` | `rgba(220, 216, 204, 0.16)` | the hairline over the figures | 1.58 / 1.52 on the field |
| `--c-insight-mark` | `#81652F` (v4.14) | `#C9A86A` | the shown month, a finding's number, the dot | as text 4.82 page · 5.04 card · 4.64 elevated / 6.78–8.31 |
| `--c-insight-mark-soft` | `#B8923A` | `#9E8253` | the shown month's dashed line; a shortfall's field at 45% | as a line **2.47–2.67** / 4.21–5.16 |

**Three readings went back to her**, since her §13 asks for the dark measurement, and her answer of
25 September (evening) settles all three. Every masthead ink clears 4.5:1 on its field in both
themes. The dark field stands 1.19:1 against the dark page: she keeps it, since a dark card stands
1.07 and all text on the field clears 4.5. The light mark as TEXT missed 4.5:1 at `#8A6E38`: her
v4.14 takes it to `#81652F`, which clears it on every light ground. The dashed line stays under
3:1: it is a line and a field, never text, and the month it marks is written under it in the mark.
Her dark values are measured, no longer provisional. Measured with the WCAG formula. No gate holds
any of it: `check-palette.mjs` measures its curated grounds and fills, and the stone is not on them
either.

**The mark is text in utilities and an attribute in drawings.** `text-insight-mark` for the
numbers and the month under the axis; the dot and the dashed line are SVG attributes
(`rgb(var(--c-insight-mark))`). A `bg-` or `fill-` utility beside `text-insight-mark` would make
the token dual-use, and the palette gate would then ask for an `--c-insight-mark-text` twin
(ADR-0017 decision 9).

**Her drawing's other eight colours carry no token** (`#F9F5EE`, `#E6E0D4`, `#E0D9CB`, `#EFEAE0`,
`#D9D2C4`, `#CFC6B5`, `#8A7F6E`, `#F4F2EB`). The page draws each on the nearest one — the surface,
the two borders, elevated, the subtle ink, the app's own ground — which is a reading sent back with
the others, not a palette of its own.

## Interaction states

All five states the audit called missing do exist in the app; the real gap was that only two were
tokenized. Recorded so the distinction is not re-litigated:

| State              | Token / class                                                                                                                    | Was                                                                               |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Loading (skeleton) | `.skeleton`, `--c-skeleton-from/-to`                                                                                             | already tokenized                                                                 |
| Focus ring         | `*:focus-visible` in `globals.css`                                                                                               | already tokenized                                                                 |
| Disabled           | `.state-disabled` (opacity 0.45), auto-applied to `:disabled` on the button/input primitives                                     | five competing opacities across ~118 `disabled:opacity-*` sites                   |
| Hover (row / nav)  | `.row-interactive` → `--c-bg-elevated`, plus `[aria-current]`/`[data-active]`                                                    | split across two conventions (`hover:bg-bg-elevated` 68×, `hover:bg-bg-tint` 64×) |
| Empty              | `.state-empty`, `.state-empty-title`, `.state-empty-hint`                                                                        | ad-hoc muted text                                                                 |
| Error              | `.state-error` → copy in `--c-text-primary` on `--c-danger-soft`, inside a 2px `--c-danger` border; lead-in in `--c-danger-text` | **impossible** — `danger` equalled `expense`                                      |

Error could not be made visually distinct while `danger` equalled `expense`; that split was the
blocker, not the styling. Disabled deliberately does **not** set `pointer-events: none` — the
`disabled` attribute already blocks activation, and removing pointer events would also remove the
tooltip explaining why the control is disabled.

The classes are the canonical form; the long tail of call sites still carrying their own opacity
or hover tint converges on them as those components are touched. Use these rather than inventing
a new opacity or tint.

## Caption figures — 10.5px and below is SANS (enforced)

> A monetary amount set at **10.5px or smaller is sans**, never the serif. The serif is for the
> answer and for a row figure — 13px and up.

**This is an exception to `.num`, and that is why it needs a gate.** `.num` means "this is money"
and carries `--f-serif` with it, which is right nearly everywhere and wrong at caption size. The
rule is not discoverable from the utility, so without enforcement it comes back on the next card:
nine sites across four cards had already drifted into it (`savings-goals`, `subscriptions`,
`budget-overview`, `category-trend`) before this was written down.

**Measured on the delivered board, not preferred.** Counting every amount in `BalanceDash.dc.html`
by rendered size and face:

| size       | her face                                          | count |
| ---------- | ------------------------------------------------- | ----- |
| 40/30/23px | Newsreader 500                                    | 15    |
| 13px       | Newsreader 500/400                                | 29    |
| 11.5px     | Instrument 400/600/700 **and** Newsreader 400/500 | 27    |
| 10.5px     | Instrument 400/600/700                            | 27    |
| 9px        | Instrument 600                                    | 3     |

At 10.5px and below there is not one serif figure on her board; at 13px and up there is not one
sans figure. **11.5px is deliberately out of scope** — she mixes the two faces there herself, so
it stays a per-element decision taken from her markup (Valutarisico's share percentage, for one,
is Instrument 700 at 11.5px).

Keep `tabular` when dropping `num`: the digit-width guarantee is the part of `.num` that is still
wanted at caption size (see the sign rule below), the serif is the part that is not.

`frontend/scripts/check-caption-figures.mjs` holds it. It reads the TSX for a type size of 10.5px
or smaller and a `num` / `font-amount` within ten lines, and it skips an element that declares its
own larger size — a 13px amount inside a 10.5px block is a row figure, and four of the gate's first
five findings were exactly that. What it cannot see is a caption sized through a shared class or a
`num` applied through a variable className; both need the cascade, which no static gate here has.

## R28 — a micro-label takes its size from HOW LONG it stands there

> A micro-label that stays on screen is **10.5px at weight 500** (`.label-micro`). It carried 600
> until her card-and-weight decision of 12 September 2026, which took the weight out of four
> groups at once — _"de hiërarchie zat in gewicht in plaats van in grootte, en dan schreeuwt
> alles even hard"_. No size changed with it. One that appears over the work
> and goes away again is **9px** (`.label-group`). The words in it decide nothing.

**That is her test as of 9 September 2026, and it replaces the table below.** The rule used to sort
by the kind of surface — drawer, popover, card head — counted in `BalanceDash.dc.html`:

| ground                                         | size       | count |
| ---------------------------------------------- | ---------- | ----- |
| drawer or popover (opens under or over a card) | **9px**    | 12    |
| card head, beside the card's own icon          | **10.5px** | 10    |
| panel section with no card around it           | 9.5px      | 2     |

The 9.5px pair falls to 9 under G3 (every size between the rungs goes to the nearest one).

**Those rows were examples and got read as the rule**, which is exactly how a settings sidebar and
a Radix listbox came to fit "neither cleanly" for three weeks. Asked again, she said the question
had the wrong shape: _"Niet kaart tegen lade — permanent tegen voorbijgaand. De vraag is niet wat
het element is maar hoe lang het er staat."_ Her reason for the split is about use rather than
taste: 9px on a surface that stays gets smaller with the day's use, and 10.5px on something fleeting
pulls attention off the choice being made. Under it a settings sidebar is 10.5 (_"dat is een
kaartkop met een andere omtrek"_) and a listbox is 9 **even when its labels are column headings**,
because naming is not reading. Every row of the old table still lands where it always did; the test
just also answers the next surface, which the table could not.

**There is no gate for WHICH rung, and that is measured rather than lazy.** She offered one — a
popover tree carries no `.label-micro`, a permanent surface no `.label-group` — on the condition
that those two trees can be pointed at, _"liever geen poort dan een poort die gokt."_ They cannot,
from a static scan: seven files carry both rungs at once (`kpi-hero`, `accounts-panel`,
`template-library`, `settings-page`, `scope-chip`, `safe-to-spend-card`, `spend-pulse`), `PageHead`
is one component whose eyebrow renders on eleven pages, and `scope-chip` picks its rung from a prop.
What a thing renders into is decided by its caller and by a portal at runtime.

**The pattern existed here before the rule did, which is how it drifted.** Five drawers already
used `.label-group`; the spending-pattern drawer used `.label-micro` and stood 1.5px too large for
weeks. Nothing in either class name says which ground it belongs to — `.label-group` is named after
the period picker's group header, its first caller, not after the rule. Renaming it would touch four
files behind the money guard, so the rule lives in the class comment in `globals.css` instead.

**The SHAPE is gated; the GROUND is not** — `check-micro-label.mjs`, in the design gates and in
preflight (#261).

What it enforces: a small uppercase label carries `.label-micro` or `.label-group` rather than a
hand-rolled copy of one; neither class is silently overruled by a size utility beside it (the
utilities layer beats `@layer components`, so `label-micro text-[9px]` renders at 9px while the
class list claims otherwise); and the definition in `globals.css` still reads 10.5px, weight 600,
uppercase, tracking from `--label-tracking`. That last rule is the one a className scan cannot do
on its own: nothing else in the repo reads `.label-micro`, so a single edit to it moves 142 sites
at once with no test anywhere going red.

What it still cannot decide is which rung an element takes, because that needs the cascade and the
component tree, the same limit that stops `check-caption-figures.mjs` from seeing a size arriving
through a shared class. So the gate checks that a label uses ONE OF THE TWO classes, never which of
the two is right.

It also cannot see a micro-label that has lost its UPPERCASE, which is a design question about the
rendered page rather than a fact in a class list. The five in `report-print-document.tsx` were
asked about rather than guessed, and she answered on 9 September: an eyebrow on a report sheet is a
micro-label, and the reason settles it without anyone arguing about paper — _"de bouwer is een
voorvertoning van de PDF. Wijken die twee af, dan is de voorvertoning per definitie fout."_ All five
carry the class now; the blind spot is unchanged and the next one will need asking too.

**The gate's DEFERRED list is EMPTY, and has been since 2026-08-24.** It once held six sites
waiting on two open questions — the micro-label COLOUR, and whether 11.5px sites may shrink to
10.5 given the long locales — plus a third that surfaced while building it, that a settings
sidebar nav and a Radix listbox fit none of the three grounds. She answered all of it: the four
11.5px sites went down to 10.5, and the two odd grounds took `.label-group`, because her original
count's third row (panel section, 9.5px) collapses into the drawer/popover row — 9 and 9.5 are not
tellable apart by eye. `regels-waarom.md` R28 §1b says so. A deferred entry that stops matching
fails the gate, so the list cannot quietly go stale — but this paragraph could, and did, for
sixteen days.

**Half of that third answer was reversed by her on 9 September**, under the duration test above: the
settings sidebar is `.label-micro` now, and the listbox keeps `.label-group` — the answer August
arrived at for it by a route that happened to be right. The August reasoning is kept rather than
rewritten, because it is the record of how a table of examples becomes a rule.

## Gaps start from her five, and there is no gate (G11)

**4 · 6 · 9 · 12 · 17.** A new gap is chosen from those unless the place asks for something else.
That is the whole rule: a starting point, not a constraint, and nothing checks it.

MEASURED BY THE DESIGNER, over 313 places: 61 at 2px, 51 at 10, 43 at 9, 42 at 8, 38 at 6, 35 at
12, 25 at 5, 23 at 7, 17 at 4, 11 at 11 — every value from 2 to 12 in use, and only 6 `--cg` and
3 `--sg`. Her own reading was "do not force it", and her five cover 187 of the 313 exactly with
the rest moving at most 1px.

WHY NO GATE, and it is the distinction that decides it. **A type size is absolute; a gap is
relational.** How large a gap should be depends on what stands on either side of it — 9px between
an icon and a title is not the same thing as 9px between two rows. A ladder covering 187 of 313
buys thirty consistent places at the price of 126 exceptions to record or 126 edits to make, for a
difference a system sees and a reader does not.

**It is the inverse of R23**, where the ladder earns its gate: `check-phone-scale.mjs` exists
because "a ninth size is invisible — it arrives as 11px on a weekday label or as `fontSize="8.5"`
on an SVG axis, which no class scan reads at all". A stray type size cannot be found by eye and can
be found by a gate.

**R23 is gated on both sides since #510.** `check-phone-scale.mjs` reads `src/components/mobile`
and nothing else, so for a year every desktop surface was on attentiveness alone — a page title
shipped at 34px with `design:check` reporting all gates green. `check-type-ladder.mjs` covers the
rest — and **the numbers here are not written down, because they move.** Run the gate: it prints
its own scope on every run. At the time of writing it read 104 off-ladder sites in 18 values against
102 recorded. A count in this paragraph is a claim about today's tree from a document that only
knows the day it was edited, and the earlier one (766 / 672 / 94 in 16) was quoted for weeks after
it stopped being true.

**"Only shrinks" is the rule and it is not what happened.** The list grew ten sites and two values
on 29 August alone, twice, and both times deliberately: her paper answer and her builder drawing put
seven sizes on the screen that are hers and not ours, and rounding them to our rungs would have
answered an open design question by rewriting her drawing. A DEFERRED entry carries that reason. The
rule the gate actually enforces is that nothing goes off-ladder SILENTLY. It allows
R28's two micro-label rungs (9 and 10.5), which the phone gate rejects for the phone — and it is
keyed on the file, the value and the class string rather than on a line number, because
`check-micro-label.mjs`'s `file:line` key broke twice in one week when lines moved above a
deferred site. A wrong gap is the other way round: the eye sees it immediately, and a gate sees
only that the number is not in a list.

A gate exists to catch what a reader cannot see. On gaps it would catch what a reader can, and miss
what they cannot.

## The type ladder is TEN rungs, and it reads a rounding table (2026-09-09)

> **9 · 10.5 · 11.5 · 13 · 17 · 19 · 23 · 30 · 34 · 40.** `34` is a page title and `19` is the one
> sentence under it — `PageHead`, on Help, Reports and Budgets.

**The two new rungs are one pair with one task, and they were already decided.** Her
`ANTWOORD-kop-40-of-34.md` of 4 September put the page title on 34 with its subhead on 19; nothing
updated `check-type-ladder.mjs`, so for five days a page title was a recorded deviation rather than
a size. Her words: _"dat is een gebrek in de ladder, niet vier plus twee afwijkingen in jullie
code"_. The cost of the gap was not the six sites — it was `budgets-header.tsx`, which reasoned
from the incomplete ladder to the design and set her subhead at 17 _because_ 19 was not a rung. A
gate that is behind its own source will argue confidently for the wrong size.

**THE TEST FOR AN ELEVENTH RUNG, and it settles the 12.5 question.** A rung is added for a TASK
that fits nowhere; never to separate two things that land on the same size — that is what weight is
for. 27 sites sat at 12.5 and 12.5 is a rung on her builder, which looked like the strongest case
there could be for a ninth. It was refused, because on 13 the group name and the envelope name meet
and 600-against-400 separates them: _"een halve pixel is geen verschil dat een lezer ziet — het is
een verschil dat een poort ziet, en dat is de verkeerde lezer."_

**THE ROUNDING TABLE WAS ALWAYS THERE AND THE GATE COULD NOT READ IT.** `tokens.css` carries it in
the comment above the sizes, rank 1, never withdrawn: `12.5 · 13.5 · 14 · 14.5 → 13`,
`11 · 12 → 11.5`, `10 → 10.5`, under 10 → `9`, `15 · 15.5 · 16 · 18 → 17`, `20 · 21 · 22 → 19`,
`26 → 23`, `36 → 34`. The gate knew only the rungs, so it could find a deviation and not resolve
one — which is why 92 sites read as 92 open decisions when 82 of them had an answer three lines
above the sizes they came from. `check-type-ladder.mjs` now prints the destination on every line.

**A SIGN IS NOT TYPE, and the test is whether the string is in `messages/`.** An arrow, a chevron,
a tick, the wordmark: glyphs from the typeface, sized in `font-size` because that is how a glyph is
sized, not because they are type. A sign is not translatable, and that is exactly what separates it
from a word. Measured cost of not having the rule: the rounding table moves the WORDMARK from 16px
to 17px, on the one element held outside the ladder since 3 September. Four sites in this tree are
signs — two wordmarks and two `€` glyphs inside amount fields.

**Her builder ladder REPLACES a rung as well as adding some**, which this file and the gate both
described as "adds five" for ten days. Her twelve are
`9 · 10.5 · 11.5 · 12.5 · 13 · 14.5 · 17 · 19 · 23 · 27 · 30 · 47`: no 34 and no 40, because paper
has neither a `PageHead` nor a dashboard answer, and her cover carries 47 where a screen carries 40.
With 19 general, her own extension is three sizes plus that replacement.

**The phone shell keeps its own seven and gains neither rung** — her instruction, not an oversight.
The phone is a separate delivery and will be its own source; `check-phone-scale.mjs` must enforce
nothing about 34 and 19 rather than invent something.

### The correction of the same afternoon: a currency symbol is type, and carries no size

> **A sign that stands ALONE is form. A sign that belongs to a word or a number shares that
> thing's size.** So a `€` is type — and it must carry no `font-size` of its own at all.

The first cut of the sign rule read "a glyph is form", and the designer narrowed it within the
hour. Her six examples — arrow, chevron, two step buttons, tick, wordmark — are each the whole
message; there is nothing beside them being read. A `€` never is: it is read WITH the amount next
to it. Give it a size and the two can drift apart at the next edit, **and that is the defect, not
the half pixel.** Rounding such a site to a rung would have fixed the value and kept it.

**So the check is stricter than the ladder: a currency symbol with its own `font-size` fails
whatever the value, 13px included.** Quieter is allowed (a muted colour); smaller is not. Four
sites in this tree carried one; **two of them sat at 11.5px, which is a rung**, so no gate had ever
looked at them. That is the whole argument for a rule that does not go through the ladder.

### 34 is the page title and has one task (the enforceable half of question 13)

Adding a rung makes a defect legal. Reports' hero net sat at 34 as a recorded deviation until
9 September, when the new rung silently made it correct — one screen where the word _Reports_,
which tells the reader nothing they did not know, spoke in the same voice as the only figure the
page is about. **The designer caught that; the gate could not.** Her fix: `--fs-paginakop` may
appear only in `PageHead`, so a 34 elsewhere is the wrong TOKEN even when the number is a rung.

This app writes sizes as Tailwind values and has no `--fs-*` tokens at all, so the token half is
not measurable here. The component half is: `check-type-ladder.mjs` holds `text-[34px]` to
`page-head.tsx` alone, with one leave since 25 September 2026: Insights' net-worth figure (below).
The three sites she moved: Reports' hero net **34 → 40** (one 40 per screen
and it is the figure, never the title), and two account balances **19 → 23**, because in her
accounts panel a row is _name 19 · balance 23 · updated-on 10_ and a balance level with its name
leaves no answer in the row. Not 13 — "names and amounts in lists" is a list row like an envelope
row, and an account is a card, and a card has an answer.

**`19` is deliberately NOT held the same way.** A rung's task is the reason it exists, not a
monopoly: `17` already carries two, her own accounts panel puts an account name on 19, and Help
puts a list question there.

### Insights: four sizes from her brief, scoped to its directory (2026-09-25)

Her Insights brief names four sizes and no rung for any of them: the masthead sentence at **52**
(§4), a finding's figure at **46** (§5), the masthead's three figures at **32** (§4) and the
net-worth figure at **34** (§9). They are explicit, so rounding them would answer a question she
has already answered. `check-type-ladder.mjs` registers them the way it registers the builder's
ladder, for `frontend/src/components/insights/` alone: the ten rungs plus 32 · 46 · 52 — a
superset, where the builder's replaces a rung — and 34 gets the page-title rule's leave in one
file, `net-worth.tsx`, because that figure is the second task her brief gives the size.
Everything else on the page goes through her rounding table (26 → 23, 22 → 19, 18 · 16 · 15 → 17,
14 · 13.5 · 12.5 → 13, 12 · 11 → 11.5, 10 → 10.5), and an uppercase label at 11.5 or less is
`.label-micro`.

Both halves are READINGS reported to her rather than settled: whether the ladder itself should
carry these sizes, and the two radii the same brief gives — 28 for the masthead and 22 for a chart
card — which are on no token, where her ruling of 9 August gives rank 1 one radius (14).

### The questions pill: one size from her answer, scoped to its file (2026-10-05)

Her A2 of 5 October 2026 sets the share in the pill's card at **52** (Newsreader, through `.num`),
where it stood at 40, the ladder's top. Explicit again, so `check-type-ladder.mjs` registers 52 for
`frontend/src/components/dashboard/questions-pill.tsx` alone, the way it registers Insights' sizes
for their directory: a 52 in any other dashboard file is still refused.

## The sign rule (enforced)

> A monetary amount's sign is **never** conveyed by colour alone — always a sign glyph plus
> tabular alignment.

`income` and `expense` remain a red/green pair **by design**; that is not the bug and re-hueing
them is not the fix. They are ΔE 2.7 apart under protanopia, so for a red/green colourblind reader
the **sign glyph is the only channel** that carries polarity. This is precisely why the rule is
mechanically enforced rather than remembered.

`frontend/scripts/check-amount-sign.mjs` runs under `npm run design:check`, `make gate`, the
preflight and CI (#1592). Two rules:

- **AMOUNT-SIGN** — an amount formatted through `Math.abs()` has had its sign stripped, so the
  surrounding element must supply it: an explicit sign glyph, a directional icon, or an
  `aria-label` carrying the signed value. Keyed on `Math.abs()`, not on proximity to a colour
  class — the latter is almost all noise (~260 colour-class sites, ~9 with a formatter on the
  same line). It found three real violations on its first run. Only a glyph that can be nothing
  else counts as the sign (#1995): U+2212 or `&minus;` in the code, or a `+` that is a string of
  its own or JSX text. It took any `+`, `-` or dash within seven lines before, so an arithmetic
  `applies + 0.005` let the auto-assign menu show money handed back in the income ink with no sign.
  The call is read across lines and through the money core's `formatMinor`; a list whose rows one
  filter made one sign is let through site by site, each with its reason, and the gate prints them.
- **SIGN-GLYPH** — the negative sign is **U+2212 MINUS** (`−`), never a hyphen or en dash. Only
  U+2212 is drawn to the digit width, so a mixed glyph breaks the column.
- **RAW-INTL** — a formatter declared **outside `lib/utils.ts`** must normalise its own sign. The
  NORMALISER rule names three functions and reads one file, so it could only ever be green about
  that file: the report builder had a fourth money formatter of its own, a bare `Intl.NumberFormat`
  under a name that does not say money, feeding seventeen printed figures with U+002D for nl, en
  and de against U+2212 for sv and fi. The gate written for exactly that defect passed every run.
  The rule reads whole-file source rather than line by line, because the constructor and its
  wrapper sit on different lines, and it prints the files it does not read — `lib/utils.ts` (the
  normaliser's own home) and `lib/money-input.ts` (an editable field whose parser reads back what a
  keyboard produces).

Where a series carries positive magnitudes (a chart's "expenses" line), the sign comes from the
**series**, not from the value — `Math.abs()` on an already-positive number would otherwise render
a misleading `+`.

**THE RULE GOVERNS AMOUNTS THAT CAN GO BOTH WAYS. A one-directional amount takes no sign at all.**
Designer's ruling, 2026-08-17, recorded here rather than at the first case that needed it — the
boundary belongs to the rule.

The sign exists to distinguish direction in a column where both directions occur. A credit card
balance never mixes: it is always the one side. There the glyph carries no information left to
carry, and it borrows a meaning that does not belong — a red `− € 842` reads as something being
wrong, when an outstanding card balance of € 842 is simply an ordinary card and € 0 is a good one.
So a card is written **`€ 842` with the word "outstanding"** beside it: no minus, no expense ink, no
error colour. The noun does the work the glyph was being asked to do, and it does it without
implying a comparison the reader cannot make.

The same test applies to anything else that can only point one way: **if the value has no opposite,
the sign is notation leaking into the interface** — the same defect as the `ø` for an average and a
code path showing in a proposal column. The nouns for these are set with the designer, not derived.

This is deliberately narrow. An amount that is _usually_ negative is still two-directional and keeps
the rule; the exception needs "cannot be positive", not "rarely is".

**Tabular alignment rested on the typefaces and now rests on the CSS — ADR-0018.** Measured from
the shipped WOFF2s, instanced per weight (the default instance alone is not evidence for a
variable font):

| Face                                            | `tnum`     | Digit advances                                                                               | Consequence                                                                         |
| ----------------------------------------------- | ---------- | -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| **Instrument Sans** (the body face)             | present    | **proportional** — `0` = 67 against `1` = 39 per 100px, spread 28 (400/500) and 29 (600/700) | `tabular-nums` is **load-bearing**; without it a column of figures really misaligns |
| Hanken Grotesk (the previous body face)         | **absent** | uniform 560/1000 at every weight the app loaded (400–800)                                    | `tabular-nums` was **inert**; columns aligned by typeface property alone            |
| Newsreader upright (amounts, both themes)       | present    | uniform per weight (1175 at the 500 used)                                                    | aligns either way                                                                   |
| Newsreader _italic_ (loaded for Insights, see below) | absent     | **not uniform** — "7" is 1308 vs 1175 at weight 500                                          | would align **only** because `.num` requests `lining-nums tabular-nums`             |

Two consequences worth stating separately, because they are easy to blur:

- **Money figures did not change face.** `.num` and `.font-amount` render Newsreader in BOTH
  themes, so amounts were never carried by the sans. What the swap moved is everything the sans
  did carry — labels, counts, percentages, meta lines, chart axes, and the amounts below 11.5px
  that R21 sends to the body face.
- **A chart axis is a column and nothing declared it.** `check-amount-tabular.mjs` waives chart
  formatter callbacks because "protection belongs on the chart's own tick style"; nine `<YAxis>`
  elements then carried no tick style at all. One rule in `globals.css`
  (`.recharts-cartesian-axis-tick text`) covers every chart including the unwritten ones, and the
  gate now **fails if that rule is deleted** — so the exemption is a delegation rather than a hole.

**The italic face was NOT loaded until 25 September 2026, and this paragraph said it was for
twenty-five days.** It was written in the same commit that dropped it: `app/layout.tsx` requested
`style: ["normal"]`, and the comment beside it said the opsz axis "is paid for twice over by
dropping the italic … that was 64 KB preloaded for nothing". `help-blocks.tsx` states the same.

The measurement above stands as a measurement of the FACE and is why the italic stayed out. What
it changed is the consequence: a component that italicised a figure did not get Newsreader italic
and its non-uniform "7" — it got a **synthesised oblique of the upright**, silently, because a
`font-style` a family cannot serve is faked by the browser rather than refused. That is the same
shape as _"a failed @font-face falls down the stack"_: nothing reports it, and `fonts.check` is not
the instrument that would.

**Insights brought it back (her brief of 25 September 2026).** Three things there are set in
Newsreader italic — the masthead's first sentence, the chosen category in the row of six and a
trip's place name in the chart — so `layout.tsx` asks for `style: ["normal", "italic"]` again and
those three get the face rather than the oblique. None of them is a figure; an italic figure would
still align only through `.num`'s `tabular-nums`, as the table says. The body face has no italic
loaded, which is why the help's emphasis stays weight rather than slant.

## Paper prints two decimals — the one exception to the sum rule (2026-09-13)

On screen `formatEur` has three kinds (`frontend/src/lib/utils.ts`, `AmountKind`): `"exact"` prints
cents (the currency's own decimals since #1906: none for the yen, three for the dinar), `"sum"`
prints whole euros (a KPI, a total, a headline: "€ 4.820"), `"row"` abbreviates from
€ 10.000 with one decimal, dropped when it is zero ("€ 12,3K", "€ 385K", never "€ 385,0K" — her
A12 of 5 October 2026), the unit picked after the rounding, so € 999.960 is "€ 1M", never
"€ 1.000K" (#2150, `utils-axis.test.ts`; the axis label the same). A chart axis (`formatAxisLabel`, given the axis's ticks) has one number
of decimals per axis: all ticks round, none ("10K, 20K"); one on a half, all with one ("10,0K,
12,5K"); the report's recharts axes read their ticks through `AxisAmountTick`. **On paper every
amount is `"exact"`.** The report builder's print document
formats every money cell, headline figure and legend value through
`formatEur(value, surface === "paper" ? "exact" : "sum")` (`report-print-document.tsx`, the
`surface` argument of the money formatters), and the paper flow's steles and segments the same way,
so a printed sum reads "€ 4.820,00" where the same figure on the dashboard reads "€ 4.820". Two
reasons, both hers: a document leaves the building and is added up by someone who cannot hover for
the exact figure (#726 G, #727), and her 13 September ruling — recorded in
`SPEC/afwijkingen.json` as A16 and A17 (v4.4; the `rang1/` copy of the same name stops at v4.3 and
never received them) — keeps the cents on sums while the legend keeps
one decimal on its shares. The paper never abbreviates (`"row"` is a screen kind): G12 of her
checklist reserves the amount column's width for its largest value instead.

## A destructive control is not painted louder than the screen it stands on (2026-08-29)

**The report builder drew a red delete button, permanently, 4px from the drag handle.** 28x28 on a
`#f2e3de` ground inside a 1px `#a54d3e` ring, on every block on the canvas, at rest.

Measured against her drawing of the same screen: she draws the two controls **identically** — 24x24
at radius 6, transparent, a `--c-border` hairline, the muted ink, distinguishable only by their
glyph — and she reveals them on hover. And in her whole builder drawing, across 380 elements,
**`#9a4834` does not occur in any property.** She paints no red on that screen at all.

**So the loudest object on the screen was its most destructive one, sitting beside the control a
reader reaches for constantly.** That is not only ugly. Deleting a block is a single unguarded
click — no confirmation, no undo, no history — while deleting a TEMPLATE, which is a name and a
list of widget ids and cheap to rebuild, gets a confirm dialog. The weight of the treatment was
inverted against the weight of the consequence, and the colour advertised the wrong one of the two.

**The ruling.** Two controls that sit together and differ only in what they do get the same
treatment; what tells them apart is the glyph and the label, not an alarm colour on the resting
state. A destructive action earns its colour at the moment of confirming, not at the moment of
being available. Where there is no confirmation and no undo, red on the resting control is a
warning the interface cannot honour — it says "careful" and then does the thing anyway.

Built in #729: both controls quiet, hover-revealed, drag first; and the block's own delete moved
into the properties panel as her text button in `--c-danger-text`, which is where she puts it. The
**guard is still missing**: there is no undo and no confirmation on either. That is a separate
piece of work and it is not closed by this.

## The state owns its control (designer, 2026-08-18)

> Een besturing die hoort bij een TOESTAND, hangt aan die toestand en niet aan het scherm dat hem
> toont — anders is hij afwezig in precies de weergave die de toestand heeft veroorzaakt.
>
> _A control that belongs to a STATE hangs off that state, not off the screen that shows it —
> otherwise it is absent in exactly the view that the state caused._

**The case it was drawn from (#413).** A credit card's settlement dialog offers the reader
candidate payments to choose from, and — once an answer exists — a way to withdraw it again
("Ik weet het nog niet"). The instruction placed that way out under the candidate list, beside
"I'll type the IBAN myself", which is where a reader who is choosing would look for it.

Setting the value **removes its own entrance**. The chosen counterparty becomes an own IBAN, so it
drops out of the candidate list; with nothing left to recognise the dialog opens on the typed field
instead — and that view had no such control, because the control had been hung on the list. A
reader who pointed at the wrong payment therefore arrived in the only half with no door, which is
the exact state the option was written for.

The repair is not "put it in both places" as a patch. It is that the condition was always the
**value** — _only visible when a value is set_ — and a condition on a value must be evaluated
against the value, not against whichever view happens to be rendering. Both views ask it now, and a
test drives the answered-with-empty-list case specifically, because that is the combination the
instruction could not have foreseen and the one where the absence would hurt.

**This is the interface form of a defect this codebase keeps finding elsewhere.** _Why two gates
that existed for exactly this were blind_ records the same shape: a gate cannot see its own reach,
so it goes blind precisely where it was pointed. Here a control could not see its own state, so it
vanished precisely where the state occurred. Both are a check attached to the wrong thing — to the
mechanism that displays, rather than to the fact being displayed.

**How to apply it.** When a control exists _because_ of a condition, write the condition against
the data and let every view that can render that data render the control. If answering the question
changes what the screen looks like, walk the after-state before shipping: the screen the reader
lands on once they have answered is rarely the screen they were looking at when they did.

### Settled: the body face IS Instrument Sans (ADR-0018, 2026-08-02)

For four months this section recorded the opposite — her tokens named Instrument Sans, the app
rendered Hanken Grotesk, and that was "a decision, not drift". The reason given was digit
alignment: Hanken's advances are uniform, so money columns aligned through the typeface, and a
swap would move that guarantee "out of the typeface and into CSS that would have to assert it on
every amount site".

**The measurement contradicted the reason.** Instrument Sans implements `tnum`; Hanken does not.
The CSS that would carry the alignment is `font-variant-numeric: tabular-nums`, which `.tabular`
and `.num` already declare and which was inert. The guarantee did not move into CSS that had to be
written — it moved into CSS that was already there and doing nothing. The owner reversed his own
decision on that evidence; ADR-0018 supersedes ADR-0017's first decision clause and nothing else.

What that leaves in this file:

- **One name for the face.** `--font-sans` in `globals.css` — her token, live at last — resolves
  `var(--font-instrument)` (Next's self-hosted copy) and then the family name. `html, body` and
  Tailwind's `sans`/`display` both read that token and spell out no stack of their own; two
  spellings drifting apart is precisely how the token said Instrument Sans while the arrays said
  Hanken for four months with nothing comparing them.
- **Weights 400–700.** The axis stops at 700; asking for 800 is a build error. The 800 the Hanken
  call requested was used at zero sites, and her own board asks for `wght@400..600`.
- **The harness remap is empty, and the two hard-coded fallbacks are gone.** `refFontMap` used to
  fall back to `?? { "Instrument Sans": "Hanken Grotesk" }` in `audit.mjs` and again to
  `?? "Hanken Grotesk"` where it was applied, so deleting the config entry would NOT have stopped
  the remap — every width the audit reported would have been a typeface artefact on the one probe
  whose job is to tell an artefact from a difference. A remap now has to be asked for by name.
- **`ff` still compares our computed family against her declared one**, and it matters more now
  that the two agree: a regression has nothing loud left to hide behind.

### Deviation: the account menu carries two links her drawing does not (2026-08-02)

Her account menu draws six rows in three groups; ours draws eight in four, the extra group being
**meetbalance.app** and **GitHub**. Measured, that is the whole of the remaining difference on this
surface — 305px against 385.5px is eight rows plus a divider, and after the row leading was
corrected to her 32px there is no size difference left at all.

**The reason it stands, in the owner's words: her drawing is not wrong, it is under-informed.** She
designed a menu without knowing this is an open-source project with a public site and a public
repository. For someone running their own copy those are functional destinations, not decoration —
the place to read what changed and the place to report what broke. A designer cannot draw what she
was not told exists.

**What this does NOT license:** a third group, or a link that is marketing rather than function.
The test is whether a self-hoster needs it to operate or understand their own install.

### Deviation: the budget row's average is a shortcut, not a caption (2026-08-02)

Her budget row prints `ø € 842` under the category name as quiet text. Ours prints the same line as
a **button**: click it and the average drops into the amount field. The owner keeps it — filling
twelve budgets by hand is exactly where that saves work.

**With one condition, and it is the reason this entry exists.** It looked identical to her caption,
so eight controls were invisible: _"acht onzichtbare knoppen is erger dan acht zichtbare"_. It now
carries a dotted underline — the lightest mark that says "this does something" without turning a
caption into a control. A future round that removes the underline to match her drawing has
reintroduced the defect, not fixed one.

The row TILE went the other way in the same pass: ours tinted per category at 12%, and it is now
her single neutral ground. The category's colour does its work in the donut and the charts, where a
mark has no name beside it; in a list where the name is right there the tint only repeats what has
already been read.

### Deviation: the wordmark stands outside the type system, on purpose (2026-08-03)

Her G2 rules the single `Lora` in her ijkpunt a fault: *"Lora is geen letter van dit systeem. De
schreef is Newsreader."_ Her prescription is `var(--f-serif)`, `var(--nw)`, `var(--nt)`, size 23.
That line and ours are the same string — `Lora, 23px, 600, -.012em` — so the ruling lands squarely
on our brand mark.

**Lora stays, and the reason is what a wordmark IS.** The owner: _"Een woordmerk is een teken, geen
tekst — dezelfde letter als de bedragen en kaartkoppen laat het logo verdwijnen in het scherm. En
dat Lora ronder en gelijkmatiger is dan Newsreader is precies wat een woordmerk wil."_ Rendered
side by side in both faces and both themes, that is what the picture shows: Newsreader is narrower
and higher-contrast, which is right for a figure and wrong for a mark.

**Her second argument holds and is applied.** The `600` and the `-0.012em` were hardcoded beside the
family, and one hardcoded value usually drags more along. They are tokens now:

| token                 | value                                      |
| --------------------- | ------------------------------------------ |
| `--f-wordmark`        | `var(--font-lora), "Lora", Georgia, serif` |
| `--wordmark-weight`   | `600`                                      |
| `--wordmark-tracking` | `-0.02em`                                  |

`font-logo` reads `--f-wordmark` and spells no stack of its own; the two wordmark sites read the
other two. The value is pinned without the typeface travelling with it — which is the whole point
of separating them.

**THE WEIGHT READ `400` FOR TWO WEEKS AND NOTHING RENDERED IT (17 September 2026).** #992 moved it
there with the figures, and the wordmark did not move, because `layout.tsx` loads Lora with
`weight: ["600"]` — one static face. A declaration the app cannot satisfy resolves to the file it
has. Measured on the running app: `document.fonts` holds a single Lora, and the string
`balance.` is **237.77px wide at 400, at 600 and at 700 alike**.

**It surfaced through the landing page, which is the one surface that COULD render it.** That site
ships the variable 400–700 file, so when `landing/src/Brand.tsx` was set to 400 on the same day —
to end the split where it spelled `600 / -.012em` against the app's tokens — it obeyed, and the
owner saw a wordmark visibly thinner on the marketing page than in the product. One declared
value, two renderings, because the two apps ship different Lora files.

So the token now says what the app does. **A true 400 wordmark is not this line**: it means
shipping a second Lora weight in the product, which is a payload decision and a designer's
decision. `check_brand_lockup.py` cannot catch this class — it measures the mark-to-word RATIO,
not the weight — so the guard here is that both numbers live in this table and the two apps are
named beside each other.

**AND THE CHECK THAT FOLLOWED FOUND THE REAL PROBLEM.** The owner asked whether Lora also carried
the landing, the favicon and the social preview. The favicon and the mark are clean — no type in
them at all, and app and landing ship byte-identical files. The landing was not: its `<Wordmark>`
set **no font-family**, so the mark inherited the body face and rendered in **Hanken Grotesk** —
a sans on the marketing site and a serif in the product, on the same two words. Its tracking was
`-.015em` against the app's `-.012em` as well.

That is a bigger inconsistency than which serif the product uses, and it is fixed: Lora is vendored
to `landing/public/fonts/` (SIL OFL 1.1, notice appended to the existing `OFL.txt`), declared once,
and the wordmark carries the app's three values. The six committed OG cards are regenerated —
**their social previews change the next time the landing deploys.**

### Five state values, corrected against her `toestanden.json` (2026-08-03)

Her state register holds 99 cells over 13 components, and until now the build had been checked
against the resting dashboard only. Reading six of those components against our source turned up
five values that were simply wrong, each verified on the running instance in both themes
afterwards rather than argued from the CSS.

| What                    | Was                              | Her cell                                                                                      | Where                |
| ----------------------- | -------------------------------- | --------------------------------------------------------------------------------------------- | -------------------- |
| Toggle knob ring        | `ring-1` — an **outset** shadow  | `schakelaar.aan.ring`: `inset 0 0 0 1px var(--toggle-knob-ring)`, both positions, both themes | `ui/toggle.tsx`      |
| Resting segment weight  | 600, identical to the chosen one | `segmentPil.rust.gewicht`: 500                                                                | `.segmented-item`    |
| Primary button border   | dark pinned it to `--pill-bg`    | `primaireKnop.rust.rand`: **geen**                                                            | `.btn-primary`       |
| Skeleton sweep duration | 1.8s                             | `--t-skelet`: 1400ms                                                                          | `tailwind.config.js` |
| Skeleton sweep colour   | `currentColor` at 8%             | "eigen grond á8% lichter"                                                                     | `.is-waiting`        |

Two of the five were invisible at rest and only wrong in a state, which is why a resting audit
could not have found them. The button's border painted nothing until `:hover` moved the ground out
from under it and left a dark rim in dark theme. The sweep mixed toward the element's **ink**, so
it lightened on `.btn-primary` (cream ink) and **darkened** on `.btn-ghost` — a shadow crossing a
button is not a shimmer, and `btn-ghost` carries `is-waiting` in the app-lock section.

The toggle is the one where her own reasoning is worth keeping: in dark, her fixture measures the
knob against the on-track at **1,00:1** — the same colour — so the inset hairline is the only
thing left that makes the knob a knob. An outset ring at 1px also grows the knob from her 16px to
18px inside a 20px track. Measured after the change: track `36x20`, knob `16x16`, shadow
`rgb(120 113 95) 0 0 0 1px inset` light and `rgb(31 39 49) … inset` dark.

### Her motion scale is now ten tokens, and the undo bar merges (2026-08-03)

**`--t-*` in `globals.css`.** `waarden.json` names ten durations and one easing curve; the product
carried every one of them as a LITERAL at the place it was used, and they were all right — which
is precisely how the skeleton sweep came to run at 1.8s against her 1400ms and stayed there. A
number with nothing behind it has nothing to be checked against. The ten are declared once in
`:root` (they are theme-independent), and consumers move onto them one at a time; the shimmer and
both button hovers are on them now. A literal that still matches is not a bug — a literal that no
longer does is, and that is the difference the tokens make visible.

> **Superseded on 2026-08-16 — these thirteen are the ones the five replaced.** The live ladder is
> at the end of this section ("Twelve durations became five"). Kept here because the entry above
> is the record of a decision, and the decision was about these names.

|                        |                                       |                        |
| ---------------------- | ------------------------------------- | ---------------------- |
| `--t-druk` 90ms        | `--t-rij` 140ms                       | `--t-kaart` 180ms      |
| `--t-chevron` 180ms    | `--t-lade-open` 240ms                 | `--t-lade-dicht` 160ms |
| `--t-neerzetten` 240ms | `--t-datawaarde` 420ms                | `--t-skelet` 1400ms    |
| `--t-toast` 8000ms     | `--t-ease` `cubic-bezier(.2,.8,.2,1)` |                        |

**The undo bar merges repeated actions.** `ui/undo-toast.tsx` has implemented her v4.11 merge —
`mergeKey` plus `mergedMessage`, counting and replaying every queued undo newest-first — since it
was written, and **no caller had ever passed either**, so the mechanism was dead and the behaviour
it replaced still stood: a second bar replaced the first and took its Undo with it. Two call sites
are repeatable by construction and now merge:

- hiding or showing a card (`dashboard-page.tsx`), keyed per DIRECTION — hiding one card and
  showing another are two different offers, and one sentence that undoes both is worse than two
  bars
- removing a category (`categories-section.tsx`), a list of rows each with its own delete

The other nine `useUndoToast()` call sites are one-shot actions where a merge would say nothing.

### The tokens existed; almost nothing moved on them (2026-08-11)

Three years of "consumers move onto these one at a time" had moved eleven call sites. What nobody
had checked was the **default**: Tailwind's `transition` utility ships `cubic-bezier(0.4, 0, 0.2, 1)`
at 150ms, and that is what every unqualified transition in this tree was using. Her curve reached
the places written out longhand in CSS and essentially nowhere else — so the product moved on
someone else's curve almost everywhere, and no gate could see it because there was no literal to
find.

Two lines in `tailwind.config.js` fix it for good:

```js
transitionTimingFunction: { DEFAULT: "var(--t-ease)" },   // 2026-08-16: now plain `ease`
transitionDuration:       { DEFAULT: "var(--t-rij)"  },   // 2026-08-16: now var(--t-vinger)
```

Measured on the built stylesheet afterwards: **zero occurrences of `cubic-bezier(0.4,0,0.2,1)`**.
An unqualified `transition` is now hers, which also makes it the right thing to write.

**Her radius ladder on the builder is gated too — `check-radius-ladder.mjs`.** Her audit A2
(3 September) found the builder drawing on a ladder of its own, `--r: 12px` / `--r2: 8px` against
14 / 9 in `tokens.css`, and withdrew it; four builder surfaces still sat on 12 and 8 on
14 September (the block frame on the canvas, three in the archive). The gate reads `--r`, `--r2`,
`--r3` out of `globals.css` (14 / 9 / 3) and refuses a `rounded-[12px]` / `rounded-[8px]` or a
`borderRadius` of 12 or 8 anywhere under `components/reports/builder/` — the two values of the
rejected ladder, and only those: a chip at 6 or a mark at 2 is a shape decision off a drawing and
not this gate's question. In `design-check.mjs` and `npm run design:radius`.

**The other half is `check-motion-ladder.mjs` (gate 17).** A duration at a call site must be NAMED
from her scale — `duration-[var(--t-vorm)]`, never `duration-180ms` and never `duration-200` —
and `ease-in`/`ease-out`/`ease-in-out`/`ease-linear` are refused outright, because there is one
curve and each of those is a second opinion about how this product decelerates. Motion that is
genuinely not on her ladder belongs in the config's `animation` block with a name, beside
`shimmer` and `card-lift`.

The gate found **26** sites, thirteen more than a grep for `duration-<number>` did: the bracketed
literals `duration-[180ms]`, `duration-[160ms]`, `duration-[140ms]` all matched her values exactly
and were therefore invisible — the skeleton-sweep failure mode again, caught before it drifted.
One had already drifted: the drag grip's icon/dots crossfade ran at 160ms where her
`toestanden.json` `kaart.sleepgreep.hover` says `var(--t-kaart)`, 180.

Two motion literals in the config went the same way: `fade-up` 0.25s → `--t-neerzetten`, and
`sheet-up` 0.28s with a curve of its own → `--t-lade-open` on `--t-ease`.

### The orb is a sundial — 'Stand' (2026-08-16)

`SPEC/studies/Balance - orb Stand.dc.html`. The hole with gold standing in it is gone. There is a
needle on a lit plate and **the length of its shadow is the reading**: full is a stub, empty reaches
the rim and stops. The direction is fixed at 24° below the horizon to the right, and that is
load-bearing rather than stylistic — a shadow that swung round the plate would mean TIME, which is
the one thing this object must not be confused with.

The denominator is untouched (`SPEC/orb-maandruimte.md`), and so is the rule it serves: the level is
DATA and moves only when the amount moves. Everything that reports a STATE happens with the needle
or the light. `Denkt` sweeps the shadow 16° over `--loop-veeg` and leaves its length alone.

**One number drives the whole object.** `--orb-n` is registered with `@property`, so it is an
animatable `<number>` and her four formulas hang off it in CSS:

```
length = (0,077 + (100-n)/100 x 0,365) x D        blur  = 1,2 + (100-n)/100 x 1,6 px   (px — optics)
glow   = n/100 x 0,135 x D                        light = Y 22% + (100-n)/100 x 24%
```

Four formulas as four transitions could drift against each other; one interpolated value cannot. It
is also the only way the plate's radial-gradient animates at all — gradients do not interpolate.
Verified against her six drawn chips at D=52 before it was trusted. The general form of this is
"One source, or the relationship is only prose", further down; the orb is its clearest instance.

**Three sizes, three roles, and R25 reads more sharply here than it did on gold:** 52 `meter` (the
only shadow that measures), 34 `besturing` — the send button, and `type="button"` because R25's gate
refuses orb material on a submit control — and 22 `merk` at a fixed stand. The component's old level floor is gone with
the bore: it clamped up to 6 because below that there was no gold left to see, and a shadow has the
opposite floor.

**A15 — the plate does not follow the theme**, on A13's grounds one object further. A13 says the
CONTENT decides the ground (a logo is not ours to recolour); here it is the LIGHT SOURCE that is not
ours, and a sundial without a sun is not a sundial. So `--orb-plate-*`, `--orb-needle-*`,
`--orb-glow`, `--orb-shadow-ink` and `--orb-dot` live in `:root` only. Exactly two values carry a
dark twin — `--orb-rim` and `--orb-lift`, the rim and the drop — and those are what make it a small
lamp on a table in dark instead of a hole in the screen. G1 closes with them: her five gold hexes
stood in twelve places with no token behind them, so the decision could not be seen.

**`npm run design:orb`** prints the ladder, the seven states, the three sizes and the sweep in both
themes at 2×, by inlining the real stylesheet off disk rather than redrawing it.

> A caught bug worth keeping, because it is the argument for `getComputedStyle` over eyeballing a
> print: the first render showed **no shadow at all** while every measurement was already correct.
> `rgba(var(--token), 0.56)` is invalid where the token is a space-separated triplet — it needs
> `rgb(var(--token) / 0.56)`. The geometry was right (22.97px at n=0, exact); it simply painted
> nothing. A print can agree with a broken stylesheet and disagree with a sound one.

### Twelve durations became five — the live ladder (2026-08-16)

`SPEC/beweging.md` v5.0. Counted across the build and her own files: **160 180 200 220 260 300 420
460 520 560 620 760** — twelve durations for five kinds of movement. Her sentence for it is the
whole argument: _that is one decision and eleven guesses, and it is why the app feels smooth in one
place and not in the next._ Naming each of the twelve, which the previous round did, made all eleven
look decided.

| token          | ms  | curve          | what it is for                                                               |
| -------------- | --- | -------------- | ---------------------------------------------------------------------------- |
| `--t-tik`      | 90  | `ease-out`-ish | a press, a tick, a toggle                                                    |
| `--t-vinger`   | 140 | `ease`         | the cursor's own rung: row hover, the ⋯ appearing. **The Tailwind DEFAULT.** |
| `--t-kaart`    | 180 | `ease`         | a chevron turning, a card answering the cursor                               |
| `--t-vlak`     | 300 | `ease`         | content arriving or leaving: opacity, blur, a menu, a tooltip                |
| `--t-lade`     | 240 | `--ease`       | a drawer opening, a card being set down                                      |
| `--t-lade-weg` | 160 | `--ease-weg`   | and closing — her pair, written out rather than derived                      |
| `--t-vorm`     | 560 | `--ease`       | geometry that is not a drawer: Zen, card height                              |
| `--t-kamer`    | 760 | `--ease`       | the page's ground, the theme, and the orb's level                            |

**Seven rungs since her ruling of 4 September, and the two new ones are a split rather than a
growth.** She was asked whether the rank-1 TIJDEN block (`press 90 · row-hover 140 · card 180 ·
drawer 240/160 · data 420`) reaches the dashboard or only the report builder, and answered: the
whole app — "maar rang 1 wint alleen waar hij iets _zegt_". Three of ours moved to meet it
(110 → 90, 180 → 140, and the drawer half of 560); the two halves that stayed needed names of their
own, because one token cannot hold two numbers. What rank 1 says nothing about — Zen's geometry,
the theme, menus and tooltips — keeps `beweging.md`'s numbers, which is why `--t-vlak`, `--t-vorm`
and `--t-kamer` did not move. The drawer pair is written out against the × 0,6 rule below, because
rank 1 writes both numbers itself and 240 × 0,6 is 144, not 160.

**What did NOT follow the split, and it is a question back to her rather than a decision here:**
the data bars (safe-to-spend, subscriptions, the two budget rails, category trend) still animate
their width at `--t-vorm` 560. They are neither a drawer nor Zen nor card height, so her table does
not place them; TIJDEN's own `data 420` suggests a rung they are not on either. Five call sites,
all in money components, all left alone until she says.

```css
--ease: cubic-bezier(
  0.33,
  1,
  0.68,
  1
); /* geometry — comes to rest, does not spring */
--ease-weg: cubic-bezier(0.4, 0, 1, 1); /* everything that leaves */
```

Four rules make the table usable: **geometry takes `--ease`, colour and opacity take `ease`**;
**leaving is × 0,6** (written as `calc()`, because the multiplier is the decision and 340 is only
her rounding of 336); **one kind of movement per face**; and **figures never move** — no counting
digits, and no bar growing from zero, which is the geometric twin of one.

Three things are deliberately NOT rungs, so they cannot be read as a sixth: loop periods
(`--loop-skelet`, `--loop-veeg`, `--loop-puls`), dwell times (`--dwell-strook`, eight seconds), and
`--t-detail`/`--d-kamer` — the 200ms her file states three times and her own five-duration table
does not carry. Reported; she is adding a sixth rung to `beweging.md`.

**What went, rather than moved.** Five springs (four panels each with their own damping and
stiffness for the same gesture), and every load-in animation — seventeen card mounts plus the bars
that grew from zero. _"Kaarten die één voor één in beeld vallen zijn een demo, geen dashboard."_

**The gate now reads the ladder instead of remembering it.** `check-motion-ladder.mjs` parses
`--t-*` out of `globals.css`, so a call site naming a rung that no longer exists is a finding in the
same run that deletes it — which is the failure that let twelve durations accumulate. It also
mirrors `src/lib/motion.ts` (framer needs a JS number, CSS needs a token) against the CSS, the same
shape `check-color-mirror.mjs` gives `colors.ts`: a copy that is checked is a cache, a copy that is
not is a second opinion.

**Zen is two things, not four — and the four-step table was retired by reading its own frames.**
Content and card now travel together on `--t-vorm`; everything that is colour changes with no
transition at all.

The table it replaces had four steps at 200 / 560 / instant / 760. Sampled on the running board,
two of them were wrong in opposite directions:

- **Step 1 at 200ms was too fast, not too slow.** It was written to lead, on the reasoning that a
  card may not shrink around still-legible text. What that produced was the opposite of one
  movement: the detail was gone by 200ms and the card then spent another 360ms closing over
  roughly 100 CSS px of _nothing_ — a hard cut followed by the slow shrink of an empty box. The
  seam everyone was looking for sat **before** step 2, not between 2 and 4.
- **Step 4 at 760ms was invisible.** Its entire amplitude is ΔL\* 0.97, about one JND on a flat
  field, while the card's skin — which is deliberately _not_ animated — snaps ΔL\* 2.03. The
  longest step in the table was the least visible thing on screen, out-measured two to one by the
  step that does not move. That is paying for motion without receiving it, so the veil is gone and
  the room switches with the skin.

The veil is worth recording even though it was removed, because the mechanism was sound: R10b says
a transition on a theme-var property holds the old resolved colour (measured at 1.07:1 for a third
of a second when the theme was switched during Zen), and painting a always-fresh layer and moving
only its alpha sidesteps that entirely. It was the right way to animate the room. The room simply
did not need animating.

`--d` is now **per column: 0 / 35 / 70**. It was a per-card delay keyed on reading order, capped at
index 12 — and it never ran at all, because `CardDetail`'s `index` defaulted to 0 and none of the
~45 call sites ever passed it. Reading order was also the wrong axis: the eye reads this board in
columns, so a DOM-order stagger crosses it diagonally.

### The lift is back, on the owner's ruling (2026-08-11)

`toestanden.json` `kaart.slepen.schaduw` says "`var(--shadow-drag)` on the lifted card, **and
nothing further**", and `tegensprakenV429` drops her own drag study's **1.2° tilt and 1.02 scale**
along with its hollow — rank 3 over rank 4. The hollow's rejection carries a reason that holds:
a hollow has to be opened by the neighbours moving aside, and that is besluitV48, the standing
board. **The tilt's does not.** V4.8 stops the BOARD from moving so you can aim at something that
is not itself moving; the card in your hand is the one element already exempt — "alleen de kaart
in je hand". Turning it costs that decision nothing.

The owner has overruled the cell and the lift ships. It is `card-lift` in `tailwind.config.js`,
`--t-kaart` on her curve, and it **unwinds to flat over `--t-kaartval`** so the card lands square:
without that it arrives crooked and snaps straight one frame later, which is the second beat her
`neerkomen` note exists to forbid.

Measured on the running board, mid-drag: **1.2°, scale 1.02**, `--shadow-drag`, the one left
behind at **0.35**, the insert line in `--c-accent`; after the drop, no overlay and no card left
carrying a transform.

### Categoriseren v4.3, the dialog half (2026-08-11)

Her C1 has three controls on the toolbar line — `Bekijk [picker] | search | sort` — and the search
is the one that grows. Ours had **five** things on that line, so R8's "one element shrinks" had
nowhere to give: the field she marks `flex:1` had collapsed to a bare magnifier while a two-word
checkbox wrapped onto a second line beside it. The flexible element had become the smallest thing
in the row. Measured after: **326px**.

|                 | hers                                      | ours was                                                                        |
| --------------- | ----------------------------------------- | ------------------------------------------------------------------------------- |
| head            | title + sentence                          | a sparkle glyph before the title — the only modal title in the tree with a mark |
| toolbar         | Bekijk · search · **sort**                | no sort control at all; the amount ranking was true by accident                 |
| summary         | one `--card2` panel at radius 11          | sentence and bar loose on the dialog ground                                     |
| sentence        | money · **transactions** · counterparties | money · counterparties, with the share tacked on                                |
| bar             | one series, three steps, always full      | two segments end to end                                                         |
| proposal, empty | dashed "Kies…" pill                       | the same pill wearing a select's chevron                                        |
| row chevron     | one glyph rotating                        | a right glyph swapped for a down one                                            |
| footnote        | a bar at the foot of the dialog           | a paragraph after the last row, 47.000px down the scroll                        |

**The bar is her sharpest point and it was inverted.** It draws where the MONEY is, not how far
you have got: ground = the tail, the biggest twenty painted over it, and what you have assigned
painted over that. Her reason — a progress bar that is empty when you open it reads as broken, and
the question on opening is not "what have I done" but "where is it". The done layer needs a
denominator frozen at the first load: assigning removes rows, so a recomputed whole shrinks under a
growing numerator and the dark part can never advance.

**The share left the sentence for the legend**, which settles her 10-August ruling structurally
instead of by a second phrasing: a claim and its measure are now one element, so a truncated list
drops both together rather than leaving "the biggest twenty cover —".

`--bar-tail` is a NAME, not a value. Her study spells the tail per theme and both land on a rung
that already exists, but not the same rung: light needs `--h2` to stay a ground under `--h4`, dark
needs `--h3` to stay visible. One definition, or it is one decision spelled twice.

**Her C2 picker is built** — `category-command-picker.tsx`, opened from `CategoryPickerButton`,
and it REPLACED the Radix select rather than joining it. Two pickers that resemble each other is the
thing this repository keeps cleaning up, so the old one is gone and its four call sites (the
workbench filter, the proposal column, the bulk target, the transaction drawer) all reach the same
component.

**Five forms still chose one category with the Radix select, and open the picker now** (#1388, the
owner's wish of 23 September 2026): the rule form (new and edit), a merchant's default, a split
part, a hand-typed transaction and the sparkline's one category. A sixth, a scenario event's form,
moved with them and left the app with scenario planning (#1392). It is the
drawer's act on other screens, so there was no design question in it. Where "no category" is
itself an answer, `CategoryPickerButton`'s `noneLabel` puts it in the picker's `leading` row —
the slot the category cell's "reset to automatic" already stands in, and the one the group picker's
"No group" uses: _No category_ for a merchant and a hand-typed row. The last read
_Automatic_ until the owner's answer of 24 September 2026, over a server that then locked the row in
Uncategorized; without a category it now goes to the engine unlocked. The rule form, a split part
and the sparkline need none: a rule and a part do not save
without a category, and the sparkline's fifth series is one category by its very name.
`frontend/src/components/dashboard/a-category-is-chosen-in-one-picker.test.ts` fails on a file that
imports `components/ui/select` and lists categories in it. Its allow-list is empty: the envelope
pickers and the parent group moved onto the picker with #1464, so a new entry needs its reason.

**One picker for every category choice on the desktop — her answers A1 and A2 of 24 September
2026.** Three optional props, and without them the picker is unchanged. `pool` is her one-row
block: move money's _Ready to assign_ (the existing term, nl _Nog te verdelen_) stands above
everything, with no square and no count and a hairline under it. It stays while typing only as
long as the word matches, and it never lands on the recents. The assign bar, move money and
`+ Envelope` open the picker limited to the envelopes, and so without the groups: at rest a group
stands above its envelopes as a kop that chooses nothing, and a search reads _Group › Envelope_
(her answer C7 of 25 September 2026). `+ Envelope` keeps the picker's own offer for a typed name,
and that offer leads to the amount step; any picker offers it only while no hit has exactly the
typed name, case aside (C7). `levels="top"` is her group picker: the
upper layer only, one flat block _all groups_ on the family total, with no recents, no indent and
no sticky row. _No group_ is the row above it. It serves the envelope's _To another group_ and the
category editor's group and parent. `multiple` is the picker with ticks, mounted as
`CategoryMultiPickerButton`: a 16px tick in a column of its own on every row, and a parent's tick
is its family, with a dash while only part of it is on. A tick does not close the picker. A fixed
last line reads _N chosen · Clear · Done_. Esc closes and keeps the choice, and the trigger reads
the first choice plus the count, per family: a family ticked whole counts once, and the labels
under the transaction list merge the same way (C7). It serves the transaction list's category
filter and the salary
cycle's income categories. The report builder's exclusion filter keeps her §23 panel: it is an
exclusion shape, and that question has gone back to her.

Her ranking when something has to give, and what it bought:

| rung                                    | what it is for                                                                        |
| --------------------------------------- | ------------------------------------------------------------------------------------- |
| search first, not optional              | forty rows with no search field is a visual scan, 836 times                           |
| the parent on every child, not optional | "Overig" under Wonen and "Overig" under Vrije tijd are two rows that read identically |
| ↑↓ / ⏎ / esc, not optional              | the one screen where someone makes hundreds of choices in a row                       |
| counts, recently used — may yield       | worth having; they give way if they crowd the row                                     |

Two consequences worth writing down. The keyboard walks ONE flat order over whatever the panel is
showing, because a per-section index is how "down" starts skipping a heading in one state and not in
another. And the panel has no chrome of its own: the ground, hairline, radius and shadow are
`PopoverContent`'s, decided once — R26, where a panel that paints its own ground gets dark backwards.

**The counts are wired, and her reason for them was not the number.** `GET /categories/usage`
returns `{category_id: count}`. Her ruling: the count is not decoration beside a name, it is _why
the right category is at the top of `Recent gebruikt` and `Beste match`_. Of sixty-eight categories
a person really uses twelve; without a tally the list is alphabetical and the same four rows are
scrolled past every time.

**The count ranks WITHIN a block, never across the list** (her ruling of 3 September 2026,
`SPEC/ANTWOORD-categoriekiezer-volgorde.md`). One block, one order, one drawing — a block that
ranks draws no levels, and a block that draws levels does not rank across families:

| block                                                     | order                                                                                      | drawing                                                                                                                                                            |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `Recent gebruikt` — empty field, on top, at most six rows | what this reader last chose                                                                | flat; no indent, the full path in the name                                                                                                                         |
| `Alle categorieën` — empty field, below it                | families on their **total** (parent + children), parent first, children on their own count | two levels: the square on the parent, 24px on the child, and **the parent row sticks** to the top of the scroll area — which is why the child there drops its path |
| `Beste match` — replaces both once something is typed     | the earlier match first, the count only settling a tie                                     | flat; no indent, not even on a child                                                                                                                               |

What forced it was measured on this install: an indent promises a parent in view, and **9 of 21
children stood above their own parent**, with the family _Wonen_ covering rows 4–31 of 32 in a
window showing nine. It retracts P5 of 14 August in the two flat blocks only, and it is the one
place where a subcategory does **not** carry its parent — the sticky parent row is the condition
that buys that, so it is not optional. A parent shows its own count there even at 0 (F1): grouped,
that number reads as "how much is in here" rather than as a rank.

**A category therefore appears twice, and `Recent gebruikt` is a SHELF rather than a selection out
of the list below it.** Filtering the recents out of the catalogue is no longer available: the
catalogue orders families on their **total**, so lifting a child out leaves its family ranked on a
sum it no longer shows. The arrows walk the visible order and therefore pass it twice — measured at
**four extra steps on a route of 36**, and only on the pure keyboard route without typing, since one
letter replaces both blocks with `Beste match`. Two things are ruled OUT: arrows that skip a visible
row ("a control that skips something you can see is worse than a row that appears twice — you look
for the fault in your own keystroke"), and a marker on the repeated row, because it already reads as
the same category from its path on the shelf and from its visible parent in the family.

**The shelf is separated by its heading and one full-width line, never by a ground of its own.**
Measured against `--card2`: the two free fills reach **1.06** (`--overlay`) and **1.12** (`--tint`)
where R5 asks **1.28** — taken in dark, where it is tightest. `--card2` is the **active row**, in
both blocks, because active is one role and takes one ground; a shelf ground would sit underneath it
at exactly the place the shelf earns its keep, step 1 of the arrow route. `--tint` is already the
sticky parent row. In `category-command-picker.tsx` the rule cancels the scroll container's padding
with a negative margin and puts it back as padding, so the line reaches both edges while the text
keeps its inset — and a test asserts those two numbers against each other rather than pinning either.

Three rules came with it, and each is a shape this repository has met before:

- **absent, not zero.** A category with no transactions is left out of the response, and when
  nothing has a count the column disappears and the order falls back to alphabetical — the bar's
  empty-segment rule, one surface over. Sixty-eight zeroes on a fresh install is a column of noise
  standing where a signal belongs.
- **it is a figure, so it goes through the formatter** (F12): "1.284", never "1284". `formatCount`
  in `lib/utils.ts` — `Intl` on the app's locale, never a bare `toLocaleString()`, which follows the
  BROWSER'S language. The grouped number is what the column shows; the noun ("1.284 transacties")
  is the accessible name, where it costs no width.
- **one call, on open.** Never per keystroke: the counts do not change while somebody types, and a
  request behind a control whose job is to answer instantly is the wrong place for one. `enabled` on
  the popover's open state; the shared cache means four triggers on a screen make one request
  (measured: 1).

Measured on the running board, typing "won": _Wonen_ first with the letters bold, then
_Wonen › Huis & Tuin_ 485, _Wonen › Gas, Water & Licht_ 84, _Wonen › Verbouwing_ 10 — count order,
each child carrying its parent. At rest: _Interne overboeking_ 3.116, _Boodschappen_ 2.678,
_Niet gecategoriseerd_ 1.235. Grouped, in Dutch.

**Her answer on the two controls (11 August).** The FILTER goes: while 1.237 of 1.238 rows are
flagged it separates nothing, which is the warning triangle again in a quieter shape. The
select-flagged control STAYS but moves and changes its timing — it is the way into a bulk edit and
without it you would set 1.237 ticks by hand, but it belongs to the table rather than the filters,
and to the moment after a first tick rather than to the resting state. So: nothing at rest; tick one
row and a line appears above the table saying how many stand, how to reach the rest, and how to drop
them. "Then the button is an answer to something the reader just did, instead of an offer they do
not yet understand." The count moved there with it — the foot of the dialog is now purely what you
DO, so one figure lives in one place.

### The row's category cell opens the same picker (2026-08-11)

The owner's ruling: the picker built for the workbench is THE picker, so the category cell on a
transaction row opens it too. What stood there was a fourth one — sixty-eight rows in a
hand-portalled list with its own outside-click handler, its own animation and **no search field at
all**, on the surface a reader touches most often.

Everything the cell genuinely needs beyond the shared component is passed IN rather than forked:

| prop          | why the cell needs it                                                            |
| ------------- | -------------------------------------------------------------------------------- |
| `suggestedId` | the engine's guess for THIS counterparty — badged, and first at rest             |
| `leading`     | "hand it back to the engine", which is not a category and belongs above the list |
| `exclude`     | a row may not be moved into `cat_internal` or `cat_uncategorized`                |

**A guess about the counterparty in front of you outranks a tally about everything**, so the
suggestion sorts first whatever the counts say.

**And the count is what yields, not the name.** Measured on the running row: the badged row carried
a label, a badge, a tally and the return chip, and the label truncated to "Vrije tijd › O…" — the
one thing you choose BY. Her rung 4 says counts may give way when they crowd the row; read the
right way round that means the tally leaves the badged row, where the badge has already said why it
is first. After: "Vrije tijd › Overig entertainment · Aanbevolen".

Radix owns placement, dismissal and focus now, so the cell lost its manual `dropPos`, its
`mousedown` listener and its portal. `getCategoryLabelParts` lost its last outside caller with the
old list and is module-private again.

### A placeholder that ate the word in front of it (2026-08-11)

The designer read `nl.json` and found three:

```text
"Je grootste inkomsten{period}e was {value} van {entity}."   →  "…inkomstendeze maande was"
"Je gemiddelde aankoop{period} is {value}."                   →  "…aankoopdeze maand is"
"doel{value}"                                                 →  "doel€ 16.500"
```

Swept mechanically it was not three. **115 strings across nineteen languages**, and the reason no
screenshot ever showed one: nothing renders differently until a value is interpolated. The braces
survive the translator — DeepL used to join its `<x>` tag to the previous word, the LLM reads `{period}`
as a word — so a check on the placeholder SET sees a perfect match.

**The rule has to survive grammar.** In Finnish, Estonian, Hungarian and Latvian a case ending
attaches to the value: `{value}in` is the language working, not a defect. So:

|                                |                                                  |
| ------------------------------ | ------------------------------------------------ |
| letters BEFORE the placeholder | a lost space — reported                          |
| letters on BOTH sides          | the placeholder is inside a word — reported      |
| letters AFTER it only          | a suffix — allowed, everywhere                   |
| whatever English itself glues  | allowed — `{count}x` is a shape the source chose |

`check-i18n-placeholder-glue.mjs` is gate 18 and reads all 68.552 strings. The 115 were dropped and
re-translated; `nl` and the one Dutch straggler (`decisionExplain.transactionRef`, "Transactie{id}")
were written by hand.

**And the translator can no longer reintroduce them.** `i18n-translate.mjs` now validates its own
output, retries the offending strings once, and REFUSES to write what still glues — the key stays
missing and the completeness check says so, which is a better failure than a corrupted sentence
that looks translated.

Found in the same sweep and fixed in Dutch: eleven strings with `{pct} %` (the spaced form is
French; Dutch attaches it), `alerts.uncategorizedAction` with no singular ("1 transacties indelen"
on the day someone is nearly finished), three keys for one sentence in `income.otherSources`, two
different sentences in `kpi.excludedNote`, a broken `forecast.basis_plural`, `forecast.runwayDays`
in the wrong order, and `assistant.monthsUnit` printing the English "mo" in a Dutch interface.

**Two mechanisms for one decision, twice.** `income-sources` and `kpi-hero` both branched on
`count === 1` in the component AND had a `_plural` key — the translator already chooses from
`count`, so the branch was a second opinion, and it is exactly how a singular came to exist in two
keys that disagreed. Both call sites now pass `count` and stop naming keys.

**Her structural question, answered by counting.** `recurring.*` and `subscriptions.*` were not one
card with two voices: **13 of `recurring`'s 16 keys had no call site at all** — its title, subtitle,
empty line, totals and uncertain-toggle included. The three that lived were being borrowed across
the boundary (two by the subscriptions card, one by the forecast card). The namespace is gone and
those three moved to where they are used. `subscriptions.*` has 30 unused keys of its own, with no
dynamic key building anywhere — worth a sweep, not swept blind.

### A dead namespace stays alive by being borrowed from (2026-08-11)

`recurring.*` was not a second voice beside `subscriptions.*`. **13 of its 16 keys had no call site
at all** — title, subtitle, empty line, totals, the uncertain toggle. The three that lived were
being borrowed ACROSS the boundary: two by the subscriptions card, one by the forecast card. That
is how a namespace outlives its own card — not because anyone uses it, but because something is
picked out of it. It is gone; the three moved to where they are used.

**Counting the successors is a different question from counting the call sites.** The first sweep
of `subscriptions.*` reported 30 unused keys, and 30 was wrong: a `_plural` key is NEVER written at
a call site — the resolver appends the suffix itself when `count != 1`. Every `X_plural` whose base
is live is live. The real number was 17.

Of those, **15 were superseded predecessors** and are removed: each has a newer key on the same
card saying the same thing, most of them left over from her v4 rename of the card.

| removed                                                                             | what says it now                             |
| ----------------------------------------------------------------------------------- | -------------------------------------------- |
| `title`, `titleCombined`                                                            | `titleRecurring`                             |
| `subtitle`, `count`, `count_plural`                                                 | `subtitleMonth`                              |
| `empty`                                                                             | `noSubscriptions`                            |
| `emptyHint`                                                                         | `emptyMechanism`                             |
| `manualLabel`                                                                       | `manuallyManaged`                            |
| `yearlyTotal`                                                                       | `perYear`                                    |
| `answerMonthlyOver`, `answerOverCount`, `answerPerMonth(+_plural)`, `answerPerYear` | `answerMonthly`                              |
| `answerSplit`                                                                       | `sectionSubscriptions` / `sectionFixedCosts` |

**Two were held back for her, on her own rule — when the choice is between dead and WAITING, keep
it and list it — and she settled them in opposite directions.**

`answerAnchor` ("as of today") is **gone**: it is the anchor for a card that answers a BALANCE, and
Terugkerend answers a year figure, whose anchor she fixed in round 9 as "is fixed for the year".
Two anchors on one card meant the old one was still standing, not that one was missing.

`profileNoticeSoon` ("Notice due soon") **stays, and is a genuine gap** — no predecessor, because a
state before the notice window opens is not the state of it being open, and computable, because the
rest of the contract family is wired. Deliberately NOT built: when someone is warned that a notice
period is coming, and where that warning lands, is a design decision she takes when she draws the
card. The key stays as the evidence that the gap exists.

**A trend across one item is not a trend.** `answerTrendUpPart` and its `_plural` were byte
identical, and at one item the singular read "on the 1 we have known for a year". The repair is not
a better singular: round 9 already says that with no item known for a year there is no clause
rather than "0 items", and that carries — **below two known items the sentence is silent**. With
`count` never under two the plural is the only form that can fire and the singular becomes
unreachable, which is how this kind of defect is meant to disappear.

**The same sweep over the whole message file reports 922 keys with no literal call site, and that
number must not be acted on.** `useCategoryName` builds `categoryNames.{id}` at runtime, so all 27
of those are alive and invisible to a text search — and where else keys are composed is unknown.
The `subscriptions`/`recurring` sweep was safe because both were checked for dynamic building
first. Any further namespace needs the same check before anything is removed.

### The transactions table: one of her six was wrong, and it was the useful one (2026-08-11)

**"There are filters" was defined three times.** `activeFilterCount` listed fourteen conditions,
`hasAnyFilter` eleven, `hasAdvancedFilter` nine. Switch on the import source, "only subscriptions"
or "only fixed costs" and the badge read 1 while the entire chip row stayed hidden — including the
chip that would have switched it back off — and, when the filter matched nothing, the card showed
the there-are-no-transactions-at-all copy instead of the filtered-empty copy with its way out. The
one state whose job is to say "a filter is hiding your rows" was the state that denied it. One array
now, `advanced` a property of each entry rather than a second list; a test pins it, and that test
fails against the old code.

**`_translateBadge` — her one wrong finding, and it found something.** The underscore means "not
called" in this codebase, so she read it as dead and asked whether the badges were untranslated in
twenty-two languages. It is called, one line down, and the table badge is correct everywhere. But
the DETAIL DRAWER read the same field straight off the parser and printed the bank's Dutch literal:
a German reader saw "Überweisung" on the row and "Zahlungsart: Overboeking" one click later. The
translator moved to `transaction-parsing.ts`, which both surfaces already import, and lost its
underscore. A hypothesis that is wrong about the mechanism can still be right about the smell.

Also repaired, and each is one of the classes she named one level further on:

|                                                             |                                                                                                                                                                                                                                                        |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `importSourceMeta` returned English prose                   | it returns a KEY; `legacy_sync` stops borrowing the PSD2 label and uses its own                                                                                                                                                                        |
| the direction chip printed `debit`                          | it prints the word this toolbar's own button uses                                                                                                                                                                                                      |
| the count pill and the page numbers                         | `formatCount`, like every other figure (F12)                                                                                                                                                                                                           |
| the amount chips abbreviated a TYPED threshold to "€ 10,0K" | `"exact"` — an echoed input is not a rounded figure                                                                                                                                                                                                    |
| the drilldown banner's `px-1`                               | gone; `mb-4 pb-3 border-b` stays, it is the footer's own shape                                                                                                                                                                                         |
| `isDrilldownActive`                                         | the same expression as `isDrilldown`, 496 lines apart — one now                                                                                                                                                                                        |
| the row's chevron                                           | it said "open this row" and was the one pixel that could not: the cell stops propagation to protect its neighbours and the chevron sat inside that shield with no handler. Made a real button, then REMOVED on 12 September — see the section below |
| the transfer arrow pointed at nothing                       | the pair map stores `null` for "not on this page" and the test was `!== undefined` — `null !== undefined` is true. With ten rows a page that is the ordinary case                                                                                      |
| a raw `cat_*` id in the banner sentence                     | while categories load it says "—"                                                                                                                                                                                                                      |
| the sticky `<thead>`                                        | the note above already declared it obsolete; there is no scroll window for it to stick in                                                                                                                                                              |
| the loading skeleton drew 8 rows                            | it draws `page_size`                                                                                                                                                                                                                                   |

**The page size is the owner's, and I never said so.** She was told 25; he then ruled 10, and the
change reached the code without reaching her. The number is his and needs no defence — the silence
was the defect.

**Two things I called decisions; one of them was a defect.** Her ruling on both:

_One "Clear all", and it is the one in the chip row._ The card had two, and they were not duplicates
because they do the same thing but because one does it in the wrong place: among the controls that
switch filters ON it reads as one more thing to choose, and the word stands without its subject. At
the END of the row it stands behind the things it removes — five chips and then "Clear all" says
which all. The same reasoning as the flagged-select control on the workbench: what undoes something
belongs with what is there, not with what you can do.

_The saved filter sets were a defect, and "a gap in the feature" was too kind a name for it._ A set
that stored nine of twelve fields handed back a DIFFERENT selection than the one it saved, without
saying so: save "subscriptions over a hundred euro", restore it, and you are looking at everything
over a hundred euro. That is the class this whole week has been about — the truncated tally, the
counterparty key, the sort order: plausible and untrue. The three fields are stored now, optional so
a set written before they existed still loads, and applying such a set turns them OFF rather than
leaving whatever happened to be on — the honest reading of a state recorded without them. No
migration: a filter set is cheap to make again. Both halves are pinned by tests that fail against
the old code.

### The transaction row keeps four facts (2026-09-12)

Six findings of the owner's, in one sitting, on the screen he reads most. Five are design; the
sixth was a defect that had been sitting in plain sight.

**The category cell did nothing over three quarters of its width, and it was measured before it
was believed.** _"Er gebeurt niks meer als je klikt op de categorie bij een transactieregel."_ On
the running board the cell is 270px and its popover trigger drew 57 — so 213px of the column was
dead. Not "the row opens instead": the `<td>` stops propagation to protect the control inside it,
so every click beside the label hit that shield and died there. A row with no category yet — the
rows that most need the picker — offered a dash and an 11px icon to aim at. The trigger is now the
cell: `w-full` plus a negative margin swallowing its own padding, 262x38 against the cell's 270,
and nothing drawn moved a pixel.

**What the row stopped carrying:**

| |  |
| --- | --- |
| the chevron at the right | gone. It said "this row opens" on a row where every pixel opens, and spent a permanent 22px beside two controls that appear only when you reach for them. The keyboard path it also was does not leave with it — the `<tr>` takes `tabIndex={0}` and answers Enter and Space |
| the account pill | it LED the second line, in a chip with a ground and a border, so the one value nearly every row shares sat at the left edge where the eye starts. It moves to the far right of the description, with no ground, no border and a `mr-3` gutter so it does not read as part of CATEGORIE |
| the second line itself | drawn only when it holds something. Nearly every row has an account, so every row used to be two lines tall for a label repeated ten times down the card. Rows measured 62.5px and now measure 55 |
| the provenance icon | a 9px glyph under the date, hidden in Zen — so a fact you could read in one board state and not the other. It is a named field in the detail panel now, in all 22 languages, which is also what makes Transacties read the same in Zen as out of it |
| 11.5px on category and date | 13px, the description's own size. _"De font grootte onder categorie, datum en bedrag moeten zelfde maat als beschrijving."_ Three columns were a rung below the fourth for no reason anyone could name |
| paging at the foot | above the rows. The card paginates rather than scrolls, so at the foot the control sat past the ten rows just read. Her border-top does NOT come with it: the column head's own rule already separates the count from the rows |

**A focusable row stays a row.** `role="button"` and an `aria-label` were both written on the `<tr>`
first and both were taken off again: a button role takes the element out of the table, so a screen
reader stops announcing "row 3 of 10" and the cells lose their columns, and an `aria-label` on a row
REPLACES its content as the accessible name — the reader would hear "open this transaction" where
the counterparty, the category, the date and the amount used to be. Measured after: six tabs from
the search field, the global `*:focus-visible` outline paints around the whole row, Enter opens the
drawer.

### The row's second pass: marks, a footnote, and one menu measured against another (2026-09-12)

Three more rulings the same day, after he saw the first pass running.

**The account is a mark.** _"Rekening pills moeten allemaal icons worden … en ze moeten ook
dezelfde maat hebben als de categorie icons en dezelfde uitlijning verticaal hebben."_ Eleven
characters repeated down ten rows said what one glyph says, and it was the one label a reader never
had to read because it rarely changes. `AccountMark` keys on `manual_account_kind` through
`lib/account-icons.ts` — the same shape as `category-icons.tsx`, and behind a module boundary for
the same reason. Measured on the running board: mark and category icon both 11x11, centres equal to
the tenth of a pixel on every row. The name is not lost — it is the title and the accessible name.
The transfer pair keeps its arrows, which he asked for by name.

**The tags are a footnote.** _"De pills met income en salary … moeten als superscript worden
getoond als icons bij een beschrijving."_ Chips on a second line are the loudest shape a row has for
the least urgent thing on it: a tag is one you gave the row yourself. One raised glyph after the
description, the count beside it when there is more than one, every name in the title — and the
second line those chips forced goes with them. `TagChips` had no other caller and is gone.

**The row menu is the account menu.** He asked for one attempt at matching the menu behind the
avatar, _"dezelfde eigenschappen (font grootte etc etc)"_, before handing it to her. It is not
similar to `header.tsx`'s row, it IS that row: 10px gap, 9/8 padding, a pill radius,
`--ctl-bg-hover`, a real focus ring, a 15px glyph at 1.3 in a 16-square box, a 13px label on a 16px
leading. What stood there drew `px-3 py-1.5`, square corners, `text-caption`, `bg-bg-tint` and an
11px glyph at half opacity — five numbers, not one of which agreed with the menu one click away.
Both panels now measure 252 wide. Four of the six rows also wore a `Copy` glyph while doing nothing
of the kind ("show every transaction from this counterparty", "make a rule", "filter on this
category"), so the column of marks said one word six times; each row carries its own now, and a
rule separates what acts on the ledger from what hands you something.

**An assertion that stopped being able to fail.** `transfer-counterpart.test.tsx` checked the
absence of a counterpart with `queryByText("Savings")`. The moment the account stopped being text
that passed unconditionally — it would have reported "the row says nothing" about a row drawing the
mark perfectly well. Both halves of that pair now query the mark's role and accessible name, so the
positive test proves the query can match and the negative one means something.

### The row's amount is not smaller — and her K4 reaches the row (2026-09-13)

_"Zijn alle lettertypes dezelfde grootte? Het lijkt alsof het bedrag net iets kleiner is."_ Measured
rather than adjusted: all four cells are 13px, as her drawing sets them. The amount is Newsreader,
and in the shipped font files at opsz 13 its digits stand **9.2px** tall at 13px against **9.6px**
for Instrument Sans — half a pixel — while the description still carried 600 beside an amount at
400, so the weight contrast did the rest. What the rules leave open: a 14px rung is refused by the
ladder (12.5 was refused for exactly this reason), 500 on an amount by her K3. What they do not:
her K4 of 12 September — _"regelbeschrijvingen in de lijst 600 → 500 … de omschrijving in de
transactielijst"_ — which had not reached this row.

Applied on her named places still at 600: the row's description, the initials bubble (one
component, so Terugkerend's initials with it), the header avatar and its copy in the account
menu, the two count badges in the transaction card and the one in the ML-review pill. No size
changed. `transaction-table.test.tsx` and `chrome-row.test.tsx` pin 500 on the row and the avatar.

**Left standing, and collected as a question to her** (13 September): the segmented pill's chosen
half, where K4 ("niets blijft op 600") and her own
`segmentPil.actief` (600, measured by `states.mjs`) contradict each other — two of her decisions,
so not ours to pick; and the round elements and row names her list does not name (the bank letter
tile, the builder's initial circles, the delta and confidence pills, the group name in the budgets
list, the 9px `.label-group` that the filter popover uses). The phone shell stays out of it: it
has its own scale.

**K4 in the builder (her stuk 3 of 19 September 2026, built 20 September).** _"K4 geldt letterlijk
voor alles wat chroom is, ook in de rapportenbouwer"_ — and she named the places: `.label-micro-9`
(the rail captions), the chosen chip (the shared constant in `inspector-controls.tsx` and its four copies: template
library, export dialog, archive vault, the cover / page / attachment chips on the canvas), the
active filter button and the 9px caption in the filter flyout, template and register row names,
the two 20px initial circles (recipient, version), the drilldown table heads in the preview pane —
23 places, `font-semibold` → `font-medium`, the class 600 → 500. The placeholder figures drawn
before the first answer went to 400 with K3 (a figure is never 500 or more). What KEEPS 600 is what
is a heading or a button: dialog `h2`/`h3`, the inspector's title line, the buttons on the canvas
and in the schedule dialog — and everything on the paper, which is A15's and not K4's. Nothing in
`guard_protected_paths.py` was touched. The block controls moved with the same commit series: top-
left on the block, unconditional (her stuk 2.1, option b) — `layout-grid-canvas.tsx`, one `left: 6`
where two placements chosen by `distanceToContentEdge` stood.

### The strip's inks: income green, cashflow by its sign (2026-09-13)

The owner's ruling, on the four-cell band under the two answers: _"de kleur van income moet altijd
groen zijn want het is altijd positief, en de kleur van cashflow moet de kleur aannemen of het
positief of negatief is."_ Income was ink, cashflow was ink in both directions — her markup's
`currentColor`, which the code carried as a deliberate choice. Now `figureTone`
(`kpi-figure-tone.ts`) decides all four figures in one place: income green, cashflow green above
zero and the expense tone below, expenses as before (rendered negative, expense tone), and zero or a
withheld figure in the neutral ink — € 0 is not income and the em-dash is not a negative number.
The icons keep their tones; cashflow's icon still inherits the label. The sign rule holds: the
minus glyph and the label carry the direction, colour never alone. The phone's own tiles were
already green/clay by tone and are untouched.

**The strip's four figures are 500 (owner, 2026-09-14).** _"De waardes net wat dikker gedrukt …
Income, expenses, cashflow en well-being."_ `.num-medium`, a rule declared after `.num` in the
same layer (`--num-weight` stays 400 for every other figure) — and not a call-site utility, which
`.num`'s own note promised would win and which measured 400 on the running board: Tailwind's
generated utilities sit ahead of `.num` in the layer, so `.num` re-asserts its token over them.
It is a deliberate step off her K3 — no amount at 500, anywhere — on this one card, by his ruling;
listed for her.

### Uitgavenpatroon breaks its scale at a third (owner, 2026-09-14)

Her R33 rescales the strip to the second-biggest day when the peak dwarfs it, and her 0.20 was
derived from the second bar alone: a fifth of the 93px band is 19px, the point where it stops being
weighable against a third. The owner's finding on the running board at August — _"1 staaf heel erg
lang en de rest allemaal heel laag … die threshold moet anders dat hij sneller dat tekentje
gebruikt"_ — measured: August's second day is 0.246 of its peak, so the true scale was kept and the
second bar stood 23px, the third 16, the median day 7. The comparison is `< 1 / 3` now
(`spend-pulse.tsx`, pinned by `spend-pulse-fracture.test.ts`); on the review ledger August, July
(0.212) and May (0.187) all break and the strip draws the second day against the rest. Nothing
summed moves. The help says "a third". Hers to revisit; listed for her.

### The state capsule is not glass any more (2026-09-12)

Her material of 11 September was `--c-bg-overlay` at 0.86 with the opacity inside the colour. The
owner overruled the colour and not the shape: _"de achtergrondkleur van de pil waar de zen switch en
kaarten aanpassen in zitten, moet toch dezelfde kleur krijgen als die van een kaart."_ No
translucent value can satisfy that — at 0.86 what reaches the eye is a MIX of the token and whatever
the capsule hangs over, so it misses a card by a few steps per channel and misses it by a different
amount once the ground curve moves underneath. `--c-glas` is `rgb(var(--c-card-bg))` in both themes;
measured on the running board the pill and a card both paint `rgb(248, 245, 238)` in light and
`rgb(30, 38, 45)` in dark.

**And its ring is the card's line (owner, 2026-09-14).** _"De border om de pill … is wit, maar die
moet dezelfde kleur zijn als de border van een kaart."_ The inset ring was white at 0.55 — glass's
edge, which on the opaque card ground read as a white border, the one line on the board no card
draws. `--glas-ring` is `rgb(var(--card-line))` now — the token `.card` draws its own line with —
one token in both themes; the dark override went.

`--glas-blur` still resolves and now paints nothing, because an opaque ground hides its own backdrop.
It is left standing because the material is hers to decide and restoring it is one value — and
`glass-is-readable-without-its-blur.test.ts` keeps the 0.80 contrast floor live for that return: a
missing alpha reads as 1, and the second reading at the floor still runs.

### The card head, and a rule written where it applies and enforced nowhere (2026-08-11)

**R16's signal and its reason are ONE prop now.** The note above them said it plainly — colour never
carries this alone, and the same sentence belongs in the reading line for everyone else — and both
props were optional, so a card could set a colour with no referent, compile, and pass every check.
The rule lived in the sentence and in nothing else. Bound into `signal?: { kind; reason }` the
compiler is the rule.

Two optional props could not express it: `signal={x ? "over" : undefined}` never narrows to one arm
of a discriminated union, so a required-when-set pair would have rejected every real call site. An
object the card either has or has not says the same thing and fits how the cards compute it.

**The measurement she asked for before drawing anything.** Three cards signal today, all three pass
a reason, and the reason reaches a sighted reader on two of them:

| card             | tile      | reason visible to a sighted reader                                                                          |
| ---------------- | --------- | ----------------------------------------------------------------------------------------------------------- |
| Inkomstenbronnen | attention | **in the reading line** — `income.answerConcentration`, the same clause                                     |
| Terugkerend      | attention | on the card, but BELOW the list in its own block, not in the reading line                                   |
| Begrotingen      | over      | **nowhere** — its note is `answerOf` / `answerOver` / `answerOverCount`, none of them the signal's sentence |

Begrotingen also set the tile and the sentence on two different conditions — the tint on
`overCount > 0`, the reason on `worstOver` — so the colour could arrive without it. One object, on
the row that HAS the reason.

**Her ruling on where it belongs, and it is a rule rather than a placement.** The reason REPLACES
Begrotingen's `answerOverCount` — "3 of 12 over budget" and "Boodschappen is € 62 over" are one
message counted and the same message named, and the named one makes the count redundant rather than
the other way round; with more than one over, the sentence names the biggest and the drawer holds
the rest. And it goes FIRST, because clauses are shed from the back: a reason at the back is the
first thing a narrow column throws away, and then the tile is a colour explaining nothing — the very
state the rule exists to prevent, made conditional on the column width.

**Half of it holds by construction and half of it cannot.** Four mechanisms were weighed against how
the cards are actually composed:

|                                                       |                                                                                                                                                                                                                                                                                  |
| ----------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CardAnswer` takes the signal and prepends the reason | **shipped** — `fitReadingLine` assigns `parts[0]` without measuring it, so "the reason survives every width" became a property of the renderer instead of a habit of whoever typed the array. Works on the node arm too, where there is no array to put anything at the front of |
| a context published by `CardHeader`                   | **impossible.** `CardHeader` is an ancestor of `CardAnswer` in none of the six cards that render both, and it has no `children`. Context flows to descendants; a sibling cannot reach a sibling. A wrapper above both would mean 34 hand-written `.card` roots opting in         |
| a runtime invariant                                   | **rejected.** The box runs a production bundle and the tiles light on real data, so a dev-only invariant never meets the state it checks — and printing the reason in production would log the owner's finances                                                                  |
| a build-time gate                                     | **shipped as the other half** — `check-signal-reason-first.mjs`, gate 19                                                                                                                                                                                                         |

The gate is what the prepend cannot do: PRESENCE. Passing the signal to the head and forgetting the
answer type-checks, lights the tile, and leaves the reason in the screen-reader span — the same
defect one level up from the one the single object closed. It requires the SAME expression at both
sites, not merely some signal at each, because a tint computed from one condition and a sentence
from another is how the colour came to arrive without its words in the first place.

**The bronze does not come back, and her reason for that is the rule stated forwards.** A clause
carrying a signal's reason must survive the trim; so it must be text; so it must not need its own
formatting. Those three hang together and there is no version where the emphasis wins without the
first one falling. And the tile already carries the colour — the same statement again in the same
colour ten pixels lower is repetition rather than emphasis.

**What the bronze was hiding was a text problem, and she asked to be shown it.** Measured on the
running card: `100% uit één bron · binnengekomen in juni 2026`. The defect is not the missing
weight — it is that ONE sentence served both states. At 34% the line reads
`binnengekomen in juni · 34% uit één bron`: identical words, different position, and previously
told apart by colour alone. The sentence states a share; it does not say the share is worth looking
at, and that is what the bronze was doing.

So there are two keys now, and **the difference is the verb**:

|            |                                                                               |
| ---------- | ----------------------------------------------------------------------------- |
| signalling | `income.answerConcentrationRisk` — "{pct}% van je inkomen hangt aan één bron" |
| plain      | `income.answerConcentration` — "{pct}% uit één bron"                          |

"Uit" says where the money came from; "hangt aan" says what happens if that source stops, which is
what the tile means. Same figure, different claim, and the second carries the risk in its words.

**Two of twenty-two locales flattened it straight back on the first pass** — French returned
"provient d'une seule source" and Swedish "kommer från en källa", both of which are the PLAIN
sentence in the key whose whole reason for existing is not to be it. A translator handed one string
at a time cannot see that the other exists. Re-asked as a PAIR with the distinction named, all
twenty carry a dependency verb. Seven then came back wrapped in the locale's quotation marks or
ending in a full stop, which the source has and a middle-dot reading line cannot take; stripped.
The completeness check and the placeholder gate were both green throughout — neither can see a
sentence that says the wrong thing.

**And the tile's screen-reader copy went.** It existed because the reason reached nobody else; now
`CardAnswer` puts the same sentence at the front of the reading line and gate 19 refuses a lit tile
whose card does not hand it over, so keeping both made a screen reader hear it twice in a row.
Measured: "100% uit één bron" from the tile, then "100% uit één bron · binnengekomen in juni 2026"
immediately after.

**The reading-line budget could switch itself off in silence.** The `ResizeObserver` hung on
`noteRef` with `[]` deps, and that span only exists when there is a note: if the note arrived later
the ref was null, the effect bailed, and it never ran again. `budget` stayed 0, which
`fitReadingLine` reads as "no budget yet" and answers with the full line — R18 quietly stopped
trimming and nothing said so. The node lives in state now, so the observer follows whether it
exists. Measured across the board: all thirteen reading lines are present when `CardAnswer` mounts,
so no card is affected today. A mechanism that depends on render order is worth repairing before it
is.

**The drawer did not line up with its card, and the repair is one definition rather than a second
number.** Measured on the running board: the card's content edge at 100, the drawer's at 96 — four
pixels, on the one pair that is supposed to read as one object that grew. `--cp-x` is the side
measure, `--cp` is built from it, `.card-wide` sets its own, and the drawer takes
`px-[var(--cp-x)]`: a custom property inherits, so a drawer follows whichever card it is in.

Three smaller ones, each a shape this file keeps meeting: a note about the drag grip standing above
a property it is not about (the props it described moved to `useDragHandle`); `CardEmpty` at
`leading-[1.55]` beside the reading line's `1.45` for the same 11.5px measure; and `CardSkeleton`
taking a `rows` prop it capped at `Math.min(rows, 2)`, so a card could ask for five and get two. The
rule is right and stays — ten skeleton rows make an empty state look full — but all nine call sites
passed 2, and a number nobody may choose does not need to be a parameter.

### The scrim, the ML menu row and the categorise head (2026-08-03)

**Every dialog painted a literal black.** `ui/dialog-shell.tsx` used `bg-black/40` and
`ui/keyboard-shortcuts-overlay.tsx` `bg-black/50` — with a 4px blur where every other overlay uses
8 — while `--scrim` has existed in both themes (`rgba(36,30,22,.38)` light, `rgba(6,9,12,.55)`
dark, byte-identical to `waarden.json`) and two other surfaces already used it. Her own dialog
specimen names both the scrim and the 8px blur. No probe could see it: the modal probe measures
the dialog root and never the overlay behind it.

In dark the change is invisible (ΔE 1.4-1.8). In light it is not (ΔE 6.4 and 15.7), and it costs
separation — the panel against the scrim goes 3.16:1 → 2.58:1 on `DialogShell`. That is her
decision and her drawing pays for it the way she draws it, with a `--line` border plus
`--shadow-overlay` on the panel. `category-workbench` was the one consumer with neither and was
leaning on the black to do its edge; it now carries the border.

**The ML-review menu row re-implemented `MenuRow`** instead of using it, and had drifted on four
numbers, two of which nobody had listed: `text-[13px] leading-[17px]` against 12.5/16 (so a 33px
row among five 32px ones — the exact bug the header's own docstring records having fixed), a raw
`strokeWidth={1.3}` where every sibling uses `stroke16(1.3)` (0.813px of painted ink against
1.219px, a third thinner), and no focus ring at all. Fixed in place rather than by importing
`MenuRow`, which is not exported and whose `href` branch renders a plain `<a>` — re-pointing the
row would turn a client-side navigation into a document load.

**The categorise modal head followed neither her studies nor our own other modal.** Five values,
and on every one her cards study, her categoriseren study and `dashboard-customize-modal` all
agreed while ours was the sole outlier: the serif not the sans, `--num-weight` not a hard 600,
-0.01em not Tailwind's -0.025em, the sub in `--c-text-secondary` (her `--ink2` #574E42 exactly)
not `--c-text-muted`, and a bordered round close button rather than a borderless hover-only one.
The title size is the one that is a CHOICE and not a correction — her two modal studies disagree
(20 in the cards modal, 21 here) and 21 is off her eight-rung ladder — so it takes 20, which our
sibling modal already carries, and the rung is a question for her.

**Her cards-modal study renders 722px where her own recap says 720**, because that file's helmet
carries no `box-sizing: border-box` and the modal declares `width:720px` plus a 1px border. She
patched `box-sizing` inline on the parent, which is proof she knew. Ours is 720 in both themes.
Recorded as a `refFix` on the reference with her recap row as its source, not as a bent probe.

### The serif was shipping without its optical-size axis (2026-08-03)

`layout.tsx` loaded Newsreader with a discrete `weight: ["400","500","600"]`. That puts next/font
in STATIC mode: it asks Google for `wght@400;500;600` with no axis tuple, and Google instances
`opsz` **out**. The file we shipped was Newsreader v26 with the same 262 glyphs in less than half
the bytes (58,152 against 132,000) — the missing half being the optical-size deltas — permanently
frozen at one instance. Her prototype asks for `opsz,wght@6..72,300..600`, so her page renders at
the optical size that matches the font size, which is what `font-optical-sizing: auto` (the CSS
initial, unset on both sides) is for.

Newsreader's width curve falls steeply between opsz 16 and 18, so one unit is worth about 2.4% of
advance. Every card title and every serif figure in the product was set at the wrong optical size.

Fixed by asking for the axis (`axes: ["opsz"]`, which requires `weight` to be omitted). Verified
in the built binary rather than in the CSS: the old file's `fvar` carried `wght` only, the new one
carries `wght 200-800` **and** `opsz 6-72`. Paid for by dropping `style: ["italic"]` — Newsreader
italic is used **nowhere** in the app, and it was being preloaded at 64 KB.

**The residual that came with it, now closed.** Ours still measured about 4px wider on an
eight-character title after the axis was restored. Read out of the two binaries, every table that
describes a letterform is **byte-identical** — `glyf`, `gvar`, `hmtx`, `HVAR`, `avar`, `fvar`, same
`fontRevision` 1.003, same 2000 upem. They differ by **seven bytes**: hers carries a `prep` table
(the TrueType control-value program) and ours does not.

That is enough. `prep` puts FreeType on the hinted path, where advances are rounded per glyph;
without it the unhinted path rounds differently, and over eight characters the two paths part by
about 4px. Proved rather than argued: launched with `--font-render-hinting=none`, the two files
measure **identical to the hundredth of a pixel** at every weight and every optical size —
65.92 / 80.08 / 65.17 against 65.92 / 80.08 / 65.17.

**Why our file lacks it: Google serves two different files for the same family, chosen by
User-Agent.** A current Chrome UA gets `…397yjA.woff2`, 132,000 B, with `prep`. next/font's own
UA (Chrome 104 on macOS) gets `…397yjIJFJpc.woff2`, 131,848 B, without. Her prototype runs in a
real browser and gets the hinted build; every next/font build gets the unhinted one.

So it is not a harness artefact — the product ships the unhinted build — but it is not a design
difference either: same outlines, different rasterisation. It is also **platform-dependent** (a
different OS or browser rounds differently) and halves on a 2x display, which the harness already
renders at. Left as is, because the alternatives are worse: next/font's UA is not configurable,
and vendoring the hinted file into the tree is what `harness/design/README.md` forbids.

**Since #1961 the app serves those unhinted files itself.** `next/font/google` fetched the four
faces from Google at every build; `frontend/src/app/fonts.css` now serves the same 21 files from
`frontend/public/fonts/` (named family, Google Fonts version, subset: `newsreader-v26-latin.woff2`),
fetched once with next/font's own user agent on 4 October 2026 and equal byte for byte to that
day's build output, with Google's rules, unicode ranges and family names unchanged and next/font's
four fallback faces and variables copied. `backend/tests/test_no_telemetry_and_no_outside_fonts.py`
pins the hashes. Not `next/font/local`: under Turbopack it names a face after the JS constant, so
"Instrument Sans" (named literally by the help figures and the harness) would not have survived,
and one call carries one unicode range. What changes: no `<link rel="preload">` for the latin
files, which next/font added, so a first visit may draw the fallback face for a moment longer.

### Twenty-eight controls had no focus ring at all (2026-08-03)

Her `invoerveld.focus` is "ring 2px `--focus-ring`, offset 1px", and `globals.css` implements
exactly that as a base rule on `*:focus-visible`. But `outline-none` is a Tailwind UTILITY, and a
utility beats a base rule on cascade layer — the base rule's own comment concedes it. Measured:
**36 class lists in the app carry `outline-none` or `focus:outline-none`**, and 28 of those give
nothing back. Focusing them by keyboard drew a caret and nothing else.

Each site was classified separately rather than swept, because the sweep is what would have been
wrong: an input with no border of its own inside a bordered wrapper is SUPPOSED to have no ring —
the wrapper should carry it. Two came back CORRECT (they re-add a ring themselves); one is
unresolved; the rest were defects, and the four riskiest were sent back to be refuted before
anything was touched.

Twenty-five are the same one-token deletion: drop `outline-none` and her value returns by itself.
Three are search fields where deleting it would have been _worse than the fix it replaced_ — the
ring would land on a transparent text run 28px inside a rounded pill, or on a 22px line floating
in a 48px box. In her terms the field is the thing carrying the ground and the 1px border, which
in all three is the WRAPPER, so those take `focus-within:outline` on the wrapper and keep the
child suppressed:

- the transactions search pill (`transaction-table.tsx`)
- the icon-picker's search box (`icon-picker.tsx`)
- the phone's transactions search (`mobile-transactions.tsx`)

`focus-within:` rather than `has-[:focus-visible]:` because each of these wrappers has exactly one
focusable child and it is a text input, which always warrants the ring.

`focus:border-accent` / `focus:border-brand` are left in place. They are a second focus treatment
she does not draw, but they paint a colour rather than suppress a ring, and removing them is a
separate judgement from restoring the ring.

### The header was compared in raw page coordinates (2026-08-03)

Cards are paired against their own card's origin; the header was not, so it paired in RAW PAGE
coordinates. That is only a shared origin if both documents put their board at the same page x —
and they do not. Her ijkpunt is a fixed 1300px board left-aligned at x=0 in the harness's 1400px
viewport; ours is a centred `max-w-[1300px] mx-auto` column, so **(1400 − 1300) / 2 = 50** sat in
every one of our x's. Proved on same-width elements exactly 50px apart on both sides, and on the
card origins themselves: 76 against 26.

With 50 baked into every cost the header's pairs scattered from dx −108 to +89: of the paired
findings, **none** sat on an element at the same x. The period chip's two text runs had swapped,
"nl" was paired with "A", and "Auto" with "NL". After subtracting each side's own board origin,
38 do.

The count goes UP, not down — 262 to 298 — and that is the honest direction: more elements pair
at all, and a pair yields property findings where an unpaired element yields one `exists`. What
remains is largely her fixture's insight sentence against ours, plus one real structural
difference the mis-pairing had hidden: our header carries three controls (theme, language,
avatar) where she draws two.

The residual dy of 4 is real and stays — her board's `padding-top:22px` against our header's
`sm:pt-[18px]` — and it had only ever reached the report as a mis-paired `pad`.

### The transactions table's chrome, judged one level down (2026-08-03)

Fifty of the loudest findings on the board were one class, and it is the table-vs-grid deviation
already recorded here — just below where the verdict for it reached. Her row is a single grid div
carrying `padding:13px 4px`, `gap:12px` and the 1px rule, with bare cells inside. A real `<table>`
cannot do that: a `<tr>` takes no padding, so all three live on the `<td>`s. Her cell therefore
paints nothing (the probe names it `doos`) and ours paints a border (`lijn`), and the cell's
height (64 against 40), width, padding, gap and inherited font-size all follow.

Scoped to that one pairing — our `lijn` against her `doos` — so it cannot reach anything else: a
text run is never a `lijn`, so type, ink and spacing INSIDE the rows still pair and are still
compared, and the row-level boxes are not `lijn`/`doos` pairs either.

Also fixed in the same pass, and a real one: the second line of the description cell carried
`mt-0.5` where her identical line carries `margin-top:4px`.

### A tie-break that had been an erasure (2026-08-03)

`pair.mjs` drops the "these are different kinds of element" penalty when the two boxes agree
geometrically, because her hand-written prototype nests one level less than React does and the
same visible line reads as text on one side and a box on the other. That exemption is right and
it is measured — 31 elements were being reported twice, once as "only hers" and once as "only
ours".

But it was written as `kindOf(a) === kindOf(b) || sameBox ? 0 : 400` — an **erasure**, not a
tie-break. A wrapper whose box coincides with a text run therefore OUTBID the text run itself. On
six cards the head wrapper won her title, and our real `<h3>` was reported as "only ours" at the
identical coordinate — with all five properties (`ff`, `fw`, `fs`, `ls`, `gapStyle`) read off the
wrapper's INHERITED type instead of the heading's declared type. That is exactly the
phantom-typeface class the file's own comments were written to kill, arriving through the fix
for it.

The weight is swept, not chosen:

| penalty             | cross-kind pairs | card titles orphaned | loudest band | findings |
| ------------------- | ---------------- | -------------------- | ------------ | -------- |
| 0 (as written)      | 42               | 6                    | 63           | 4845     |
| 12 (first proposal) | 36               | 5                    | 58           | 4812     |
| **40**              | **8**            | **0**                | **52**       | **4781** |
| 90                  | 0                | 0                    | 46           | 4775     |

12 fixes exactly one of the six cards. 90 looks best on the count and **breaks the case the
exemption exists for** — her `icoon 391.7x66` stops pairing with our `vlak 392x55` and is
reported as an orphan. 40 fixes every title, keeps 471 wrapper pairs, and the paired count goes
UP rather than down.

Mirrored in `alignCost`, which had kept the flat 400 — so the greedy pass and the
order-preserving pass had disagreed about the same pair, and an element matched by one could not
survive the other.

### Everything that only exists after an interaction (2026-08-03)

The board audit measures the RESTING state. Her ijkpunt carries **fifteen surfaces that open**,
each bound to its own state variable, and not one had ever been rendered — so every number this
harness has reported is about the board before you touch it. The owner found it by clicking one
open. `harness/design/laden.mjs` is the pass that closes it.

This is the inventory of the same question for everything else, made BEFORE the repair rather
than after, because that is how the fifteen were missed in the first place.

| what only exists after an interaction       | measured by                                                                                                                                         |
| ------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| the fifteen expanding surfaces on her board | `laden.mjs` (new)                                                                                                                                   |
| hover on a card, a row, the ⋯, a button     | `states.mjs`, 6 of her 99 cells, one-sided against her JSON                                                                                         |
| keyboard focus                              | `states.mjs` for the card and the ⋯; every other control **nothing**                                                                                |
| the pressed state                           | **nothing** (her `primaireKnop.actief`, confirmed to exist in round 15)                                                                             |
| an open menu, dialog, panel, modal          | `component.mjs`, 10 cases, **one state each**                                                                                                       |
| a filled form                               | **nothing**                                                                                                                                         |
| an error after submit                       | **nothing** (her `paneel.bijPoging` is the specification)                                                                                           |
| a validation error in one field             | **nothing** (her `invoerveld.fout`)                                                                                                                 |
| scroll position, a sticky head, a long list | **nothing**                                                                                                                                         |
| a second page of the transactions table     | **nothing**                                                                                                                                         |
| a card in empty / loading / error / partial | `states.mjs` partly, and never against her drawing                                                                                                  |
| a toast, and a second toast merging into it | **nothing** on the board; the merge itself is unit-tested                                                                                           |
| a card being dragged                        | driven and measured 2026-08-11 — lift angle, scale, shadow, the leftover at .35, the insert line, and that nothing stays transformed after the drop |
| the phone at 390px                          | **nothing, by her decision** — `SPEC/telefoon.md` v3: "geen bron in dit pakket"                                                                     |

Two of these are wide enough to be their own rounds: her **99 state cells over 13 components**
(`states.mjs` drives six) and her **twelve reference files no harness case opens**.

### Why two gates that existed for exactly this were blind

`bronnen.mjs` counts the sources this harness has never opened — and hard-coded
`NOT A SOURCE studies/` on a claim she **retracted** in this package (`referenties.md`: _"Met
'GEEN BRON' op alle 40 hadden de panelen, de modal, de menus, de dialogen en de assistent geen
enkele visuele bron"_). It was told the twelve references were not sources.

`audit.mjs` compares her board with ours and deliberately settles both sides into the resting
state first — for a good reason, since a stray pointer made a card report its hover border as a
resting value. The reason is right and the consequence was never written down.

**So both gates were built to cover blindness and went blind themselves, and the pattern is that a
gate cannot see its own reach.** Every gate now ends with a line naming what it does NOT cover,
and that line runs in the output rather than sitting in a comment — because a limit that only
exists in a docstring is a limit nobody reads on the day it matters.

### Her drawers say what you can do about it; ours said what there is (2026-08-03)

The owner drew the rule out of the whole set and it holds on every one of the fifteen: **her
Vermogen drawer separates what you paid in from what the market did, her Welzijn drawer names the
one part that would move the score, her Terugkerend drawer says WHY an amount is uncertain.** Ours
showed figures. A drawer that only shows numbers has missed its point.

Built:

- **Vermogen** now splits the twelve-month change — grown / paid in yourself / value of holdings —
  and closes on the sentence naming which of the two moved. `grown = paid-in + revaluation` is an
  identity, so nothing is invented: the change comes from the history series the chart already
  draws, and the paid-in half is the sum of net cashflow over the same months. The remainder is
  labelled honestly in the code: revaluation is most of it, but a category excluded from cashflow
  lands there too — her own excluded-categories drawer says so — and so does a manual correction.
  The drawer also names the two ends of the line, and no longer repeats the answer standing above
  it. _(2026-08-18: the identity holds only while both terms answer for the same accounts over the
  same span — the split is now withheld, with a sentence saying why, when a leg entered the window
  or the series is younger than it; see `netWorthSpan()` in `net-worth-breakdown.ts`.)_
- **Welzijn** opens on what the four parts are and no longer closes by restating the score, which
  her own study strikes out by name.
- **Uitgesloten categorieën** now says where those categories DO count ("wel in je vermogen"),
  which is the half that answers the question the drawer raises.

Two gate findings on this same code, both kept rather than waived. `check-caption-figures` caught
a 10.5px figure in the serif — a real R21 violation in the new endpoint line. `check-amount-sign`
caught `Math.abs` on an amount; that one is a genuine extension of the rule rather than an
exception, because a reading line that says "your holdings lost € 678 in value" carries the sign
in WORDS. The discharge now requires both halves — a test of the value against zero AND a
translated sentence chosen by it — and a bare `Math.abs` on an amount still fails, verified.

**Five of the seven drawers live behind the money guard** (`budget-overview`, `safe-to-spend-card`,
`subscriptions-card`, `cashflow-waterfall`, `spend-pulse`), so they reach the operator as patches
for review rather than as commits, each with its arithmetic stated.

### A guard that enumerates ways in will always miss one (2026-08-03)

Three times in one day a gate covered the thing it was named for and not the way round it:
`bronnen.mjs` on a retracted premise, `audit.mjs` on a resting state, and the path guards on the
route rather than the result. The third was found by falling into it — a `git add -A` swept five
money-guarded cards into an unrelated commit, because the guard refuses an Edit and a shell write
and nothing looks at staging.

So the guards were put to the question mechanically: **which command reaches a protected file
without naming it in a way the guard reads?** Twenty-four candidates, judged by handing each one
to the hook as a string. Eleven were already caught, including a `..` detour and an absolute path.
Four were holes and are now closed:

| route                                         | closed by                                          |
| --------------------------------------------- | -------------------------------------------------- |
| `git mv <protected> elsewhere`                | the git subcommand list                            |
| `git rm <protected>`                          | the same                                           |
| `git add <protected>`                         | the same, plus the commit guard refusing the index |
| a path literal inside a `<<'PY'` heredoc body | the body is now scanned                            |

**Seven cannot be closed by reading the command, and that is the finding.** A path the script
composes (`"dashboard/" + name`), a glob, a directory handed to a codemod, `prettier --write` over
a folder, a symlink, a script in a file, an npm script — each reaches the file without the path
ever appearing where a token scan can see it.

`notice_protected_changed.py` therefore does not read the command at all. It asks git what
CHANGED, which is the one question that has no way round it, and reports every protected file that
is modified however it got that way. It runs after the tool, so it is a notice and not a refusal —
the refusal it feeds is the commit guard, which denies an index holding a protected path. Together
a protected file cannot reach history without the maintainer being asked, and no new route has to
be imagined for that to hold.

### The states round: eight components that had never been driven (2026-08-03)

`states.mjs` put the app into 6 of her 99 state cells and said so at the bottom of every run.
Eight of her thirteen components had NOT ONE cell driven — orb 0/12, invoerveld 0/8,
primaireKnop 0/6, meter 0/6, segmentPil 0/5, schakelaar 0/4, toast 0/4, paneel 0/2. The scope
line was honest and nobody acted on it for a week, which is its own lesson: a gate that reports
its gap beats one that hides it, and still does not close it.

**42 checks over 6 states → 82 checks over 29 states.** Three of her round-15 rulings became
buildable rather than only measurable and were built first, so the checks measure the settled
answer:

- **`segmentPil` rest is MUTED and hover goes to SECONDARY.** We had argued for secondary at rest
  and she granted the argument was good on its own — then killed it on the other cell: secondary
  is where the hover goes, so putting rest there leaves hover no step and it becomes invisible.
  And `--c-text-primary` on hover, which we shipped, makes a pill you merely pass over as dark as
  a chosen one, so hover claimed "selected".
- **`primaireKnop.actief` exists.** She had forgotten to write the cell; our own evidence was her
  hover cell reasoning about the duration of a press. Pressed is the RESTING ink at 90ms
  (`--t-druk`), reached from hover at 140ms — one axis, two directions, two speeds, no new token.
  We painted it the same as hover over 140ms, so pressing was invisible and slow.

**One real bug, caught the first time the state was ever measured.** `.is-waiting` set
`animation-delay: 200ms` ABOVE `@apply animate-shimmer`, and `animate-shimmer` expands to the
`animation` shorthand — which resets every longhand it does not name. Her "show it only after
200ms" had never happened.

**Three failures that were the measurement**, each fixed rather than accepted: the toggle's ring
read the first shadow layer (Tailwind's ring compiles to two — an offset shadow and the ring), a
run measured a build that predated the CSS it was checking, and the meter track compared against
`--card2`, a token that does not exist here. That last one is worth reporting to her: her
`waarden.json` entry for `--card2` is a **mangled comment block** rather than a value. The same
text settles the question in words — "GRONDEN VAN EEN METER — gesloten lijst (v4.5):
`--c-bg-surface` · `--c-bg-elevated` = het eigen spoor. Verder geen" — and our tracks are on
`--c-bg-elevated`, so eighteen correct bars had been called wrong.

**`invoerveld` stays at 0/8, deliberately.** Her component is built (`ui/field.tsx`, a faithful
port of her `Veld.jsx`) and imported by nothing but its own test, so none of her eight cells can
be read off the element she drew. Reported once as UNMEASURED with that reason rather than
claimed against a hand-rolled substitute — and it is why the field question is still with her.

### The references round: which of her seventeen is compared, and by what (2026-08-03)

Twelve of her seventeen reference files had no comparison at all, and the reason nobody noticed is
worse than the gap: **the harness's case list lives in `local.config.json`, which is gitignored.**
Which of her surfaces are measured was a per-machine fact — unreviewable, unratchetable, and
invisible when it went backwards. The tracked example config carries two placeholder cases called
`some-menu` and `some-panel`.

`harness/design/referenties.json` is the tracked half. Not the paths (those stay per-machine) but
the DISPOSITION: for each of her seventeen, what compares it, or why nothing can. `bronnen.mjs`
reads it and prints the tally every run, and fails when an entry claims to be covered without
naming what covers it — a "covered" with nothing behind it is a gap wearing a verdict.

|                    |                                                                                                                                                                                      |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **9 case**         | accountmenu · accountmenu in situ · paneel · paneel standaard · modal kaarten aanpassen · categoriseren · dialogen en rekeningen · terugkerend uitgewerkt · uitgavenpatroon periodes |
| **3 covered**      | uitklapmenus → `laden.mjs` · vijf kaarten en toestanden → `states.mjs` · slepen en lange lijsten → her own `toestanden.json`, which SUPERSEDES that file                             |
| **1 gate**         | lege kaarten → `check-empty-sentences.mjs`                                                                                                                                           |
| **4 incomparable** | assistent · orb · samenvoegen terugkerend · terugkerend samen                                                                                                                        |

The four incomparable ones each carry their reason. Two are her own later decisions overtaking an
older file (the assistant card she removed in round 11; the orb whose drawing disagrees with her
own ijkpunt). Two are not surfaces at all — a choice page showing three variants of one card, and
a three-column argument for merging two cards, one of which we deliberately no longer have.

**`check-empty-sentences.mjs` — and why it is narrower than her rule.** Her `lege kaarten` table
types twenty-one cards `wacht` / `doe` / `verberg`, and a waiting card's sentence names the
threshold that ends the wait. The obvious gate — "every empty sentence carries a number" — **fails
her own copy**: 13 of her 21 sentences carry a digit or a numeral and 8 do not, because for those
a number would be wrong ("Deze kaart is leeg als het goed gaat" is the whole message). She warned
about exactly this shape in round 15, about a different gate.

So it judges nothing about quality. It catches one thing: a card-level sentence that says only
that something is absent, with no when and no what-to-do. Calibrated so all twenty-one of hers
pass. It found two, one of which was the gate's own regex missing "toe te voegen" as an
instruction; the other was real — "Nog geen portefeuille gekoppeld." is a full stop where her
Beleggingen row says when the card appears. One sentence is accepted by name since her answer
A13 of 5 October 2026 (#2181): the notifications line keeps only "Niets dat je aandacht
vraagt.", and the gate's `ACCEPTED` holds it under its key and in her words, so a change to it is
judged again.

**AN AREA CHART MAY NOT CLOSE OVER A GAP.** The same rule as an empty sentence, one layer down: a
shape must not assert a value nobody recorded. Vermogen's resting line breaks where a day was
never written — `M` starts a new sub-path rather than sloping across the hole — and when a fill
was put underneath it, that fill had to break in the same places. An area closed across the gap
paints a level for days that have no measurement, and unlike a missing line segment it does not
look like an absence: it looks like data. So the fill is built per SEGMENT and not over the
series.

Worth doing before it can be seen: on today's fixture there are no gaps, so the two builds are
pixel-identical. The difference appears the first time a sync misses a day, which is also the
first time anyone would trust the picture without checking it. The next area chart in this
codebase will meet the same question, and the answer is that the fill follows the line's own
breaks.

**A CALCULATED STRETCH IS DOTTED, NOT PALER** (#1559, her answer 1b of 26 September 2026). Before
the first stored snapshot Vermogen's points are calculated from bookings and dated values, not
measured. The line over them is dotted — `2 3`, in the line's own colour and width — and turns
solid on the first measured point, in the drawer and in the resting spark; the fill under it keeps
its one tone. A step is dotted when it starts at a calculated point, so both halves share the
first measured point and the line has no seam.

**And a hole in the i18n workflow, found on the way.** `i18n:translate` fills MISSING keys; it does
not re-translate a CHANGED one. Rewriting the English left twenty locales carrying the old
sentence and reported "nothing to translate". The fix for now is to delete the key from the other
locales so it re-fills — worth a gate of its own later.

### The overlay ground: named, measured, and deliberately not wired yet

The delivered components consume five short names on top of the set the dashboard already
uses. None are new colours — every one already exists as a token, they just had no alias:

| delivered alias   | our token           |
| ----------------- | ------------------- |
| `--overlay`       | `--c-bg-overlay`    |
| `--sh-overlay`    | `--shadow-overlay`  |
| `--ctl-bg-hover`  | `--ctl-bg-hover`    |
| `--selected-bg`   | `--c-selected-bg`   |
| `--selected-text` | `--c-selected-text` |

`--overlay` is the one to be careful with, and the care is measured rather than felt.

**In dark, `--c-bg-overlay` (#1F2731) is LIGHTER than every card ground** — base #0F1216,
surface #151A20, elevated #1C2229. So any token defined as "one step up from a card" points the
wrong way on it. Our own dark tokens, measured against both grounds:

| token             | value     | on `--c-bg-surface` | on `--c-bg-overlay` |
| ----------------- | --------- | ------------------- | ------------------- |
| `--ctl-bg`        | `#1E252E` | 1.13                | **1.02**            |
| `--ctl-bg2`       | `#222A33` | 1.21                | **1.04**            |
| `--ctl-bg-hover`  | `#232B35` | 1.22                | **1.05**            |
| `--c-selected-bg` | `#1B2530` | 1.13                | **1.03**            |
| `--c-border`      | `#242C35` | 1.24                | **1.07**            |
| `--c-border-soft` | `#1E252D` | 1.13                | **1.03**            |
| `--pill-bg`       | `#2A3038` | 1.31                | **1.13**            |

These are elevation steps, not graphical objects, so 3:1 is not the bar — the bar is whether the
form is legible at all. On the overlay ground it is not, and dark rule 1 sets `--ctl-line`
transparent, so there is no hairline drawing the shape either.

**Now wired, and wired together** (v3.5 components). The alias makes the ground reachable and the
scoped override set is what makes it survivable, so they landed in the same change: every alias
above is a Tailwind utility (`bg-bg-overlay`, `shadow-overlay`, `ctl-bg-hover`, `selected` /
`selected-text`), and every surface that FLOATS carries `.op-overlay` — the account menu, the
cards modal, the period popover and the wellbeing dropdown. A panel does not: it sits on
`--c-bg-base`, where the card values are right.

**What a floating surface is made of, and why `.card` is not it.** Ground `--c-bg-overlay`,
shadow `--shadow-overlay`, and in dark the scoped set. The period popover used `.card` — the
same `--c-bg-surface`, the same border, `shadow-soft` — and it opens directly over the net-worth
card, so it read as having LANDED on that card rather than hovering above it. Two identical
cards stacked are a collision; no amount of repositioning fixes it, because the problem is the
paint. Her own component says exactly this, and the popover probe now measures it.

**The scoped set grew by one, and the seventh was found by measuring rather than by reading the
list.** The delivered dark modal paints its head band `#171D25`. Her spec says the band is
`--c-bg-tint`, and on a card that is correct — but in dark the tint (`18 23 33`) lands _below_
the overlay it is supposed to lift (`31 39 49`), so the band read as a hole rather than a header.
`#171D25` is this scope's `--ctl-bg2` exactly. So `--c-bg-tint` joins the six: same rule, one
token further. Recessed still goes down; raised still goes up.

**R26 closed in her v4.19 — five surfaces, and three of ours were still on the card ground.**
She bound `--overlay` in her own reference and corrected her own count: it was never four but
**five**, the fifth being the reliability popover, plus the two 8px arrows on her popovers —
seven places for five surfaces. Ours has no arrows, so five is the whole count here: the period
picker (already right), the excluded-categories dropdown, the copilot panel, and — through the
one shared `ui/popover.tsx` — the notifications panel and the reliability popover. Measured in
dark on the review instance, all five now read `rgb(31, 39, 49)` against a card at
`rgb(21, 26, 32)`.

**The modal carve-out is gone, and killing it cost a round because the measure was wrong.**
R26 used to except a dialog panel by name — "a dialog panel is `.card`" — on the reasoning that its
scrim delivers the separation. We tested that premise with a contrast ratio and reported a dialog on
the card ground at 1.11:1 through our scrim, too low to ratify. She turned the same formula on R26
itself: **an overlay over a card in dark is 1.16:1**, lower than the case we rejected. If 1.29 is
too low then 1.16 is too, and R26 refutes itself.

R26 works, so the instrument was wrong. A contrast ratio is a text measure — it asks whether a
letter lifts off a ground — and near black it bottoms out, where two plainly different surfaces both
land around 1.1. For two large adjacent surfaces the measure is **L\***:

|                                                      | ΔL\*                |
| ---------------------------------------------------- | ------------------- |
| overlay on card — the threshold R26 rests on         | 6.29                |
| a dialog on the card ground, over the veiled page    | **5.46** — under it |
| a dialog on the overlay ground, over the veiled page | **11.75**           |

The carve-out handed a dialog the one ground that fails its own rule's threshold. In light none of
it matters (32.3 against 33.6); dark decides it, as it decided R26 itself.

_Our own scrim, measured, since the question turned on it:_ 38% in light and 55% in dark, and the
page's text is still readable behind it at 6.34:1 and 3.38:1 — a veil, not a lid. Two of our four
scrims also carry `blur(8px)`. Her ruling on that: blur separates the CONTENT, the ground separates
the SURFACE — two jobs, no trade. Three kinds of scrim, one answer.

Nothing changed in the tree: our four dialogs were already on the overlay ground.

**And the gate over it was green the whole time.** `check-floating-ground.mjs` triggered on a
`role=` in the source, which our shared popover never has — Radix assigns it at runtime — while
the other two name no role at all. It now takes a second mark, her own test: an element carrying
`shadow-overlay` is checked for its ground. Verified by putting the card ground back and watching
the gate fail on it. What it still cannot see is a floating panel that names neither mark, and it
says so on every pass.

**Both card transitions are gone (R10b, her finding 6).** `box-shadow` is on her allowed list, but
its value here comes from `--shadow-card-rest`, a theme var, so a switch to dark held the old
resolved shadow. The 760ms room fade under Zen was the worse one: the argument for keeping it was
that Zen is not a theme switch — true of the switch, false of the declaration, which sits on the
body for as long as Zen is on. Measured light→dark with Zen on: the ink flipped in the same frame
to `239 228 210` while the ground was still `240 236 227` and only reached `28 34 41` after
~400ms. **1.07:1 for a third of a second.** The rest state's movement is carried by the detail
layer's blur-and-fade and by the shapes clamping — opacity, filter and display, which no theme
re-resolves.

### The card hairline is not the control hairline — and light cannot tell you that

`--card-line` has existed in both themes since the palette landed, with no Tailwind utility. Every
card therefore reached for `border-border` instead, and nothing looked wrong, because:

|       | `--card-line` | `--c-border`                |
| ----- | ------------- | --------------------------- |
| light | `#E3DED2`     | `#E3DED2` — identical       |
| dark  | `#1B212A`     | `#242C35` — visibly heavier |

A light-only check can never see this, and the reference pages in the handoff are all rendered
light. It surfaced only when the component harness ran the same cases with `--theme dark`, where
it appeared as one row — `section.border ref=1px rgb(27, 33, 42) app=1px rgb(36, 44, 53)` — on
five panels at once. `border-border-card` is the utility; cards use it, controls keep
`border-border`.

### Settled by the designer: positive amounts in dark are SAGE, not cognac

Measured on three cards (`card-inkomsten-vs-uitgaven`, `card-prognose`, `card-vermogen`): her
v3.5 dark block paints a positive figure `--pos` **#84A992**, a sage green. The app's
`--c-income` token is #84A992 too — identical — but `.dark .text-income` repainted every text use
to `--accent-warm` **#C67E3F**, a cognac. The token agreed with her; the rendering did not.

That override was deliberate and argued — the dark theme's warm treatment, with a measured
contrast case and a scoped exception for the income-soft ground where the cognac dropped below
AA. It reached **159** `text-income` sites, so it was put to the designer rather than flipped.
**She ruled for her value**, and all three rules are now gone from `globals.css`: the repaint,
the settings scope's warm `bg-income-soft`, and the `[class*="bg-income-soft"]` exception that
existed only to undo the repaint where it failed AA. Both entries are out of
`check-css-overrides.mjs` too.

Nothing was traded for it. AA **improves** — 5.48:1 on the income-soft pill and 7.10:1 on a card,
against the override's 4.26:1 and 5.52:1 — and defect 4's long-open ΔE half closes with it: dark
income used to render byte-identical to accent (OKLab ΔE 0.0) while the token-reading palette
gate measured a healthy separation and saw nothing at all.

The lesson worth keeping is the shape of the question, not the answer. This one was **found by
measuring** (the component harness in `--theme dark` on three cards), **not resolved by
measuring** — a collision between a delivered value and an audited decision is the designer's
call, and the right move was to hold it, name it here, and wait.

### Two grandfathered hues lost their last consumer

The account chips coloured their icon by account: `--c-sky` for a savings account, `--c-violet`
for a manual one, the bank's brand colour for a synced one, `--c-accent` otherwise. The delivered
design draws one distinction, not four — a house outline in `--c-text-muted` when the bank syncs
the account, a plus-in-a-circle in `--c-accent` when you added it yourself — so all four went.

Three things were wrong with that function beyond not matching:

- **`--c-sky` (H 257) and `--c-violet` (H 338) are two of the five hues this document lists as
  grandfathered and explicitly not precedent** — 75° and 55° from their nearest neighbours. After
  this change `--c-sky` has **zero** consumers in the tree, and `--c-violet` has exactly one: the
  wikidata source badge in `merchants-section.tsx`, already recorded as known defect 17.
- **the bank branch was dead.** It looked for a hex in `BankMeta.bg`, which has held a Tailwind
  class name (`bg-bg-elevated`) since bank colours were neutralised — so the regex never matched
  and every synced account silently fell through to the accent. Nobody could have seen the
  difference it claimed to draw.
- **in dark it returned one colour for everything**, so the distinction did not exist there at all.

### `.dark .card` beat the utility it was meant to extend

`--card-line` was pointed at the `.card` utility (see above) and nothing changed in dark. The
reason is specificity: `.dark .card { border-color: rgb(var(--c-border)) }` sits at (0,2,0)
against the utility's (0,1,0), so the override re-asserted the heavier hairline in the one theme
where the two tokens differ. Both had to move. A dark-only override that restates a value rather
than adjusting one is worth a second look whenever the base changes.

### `.label-micro` sat in the utilities layer, so a colour utility could not modify it

`label-micro text-warn` rendered in the READING ink, not the warning one: both classes live at
(0,1,0), the class is emitted after Tailwind's generated utilities, and source order decided it.
The account card's "bijgewerkt" line therefore carried a warning triangle in muted grey while the
bank table beside it used `--c-warn-text`, and a badge in the notification matrix had been losing
`text-brand` the same way. `.label-micro` moved to `@layer components`, where a modifier can win;
anything without a colour utility renders identically. Measured after the move: `#7A5F16`, equal to
the table. **A typographic base class belongs in `components`, not `utilities`** — the same family
of defect `check-css-shadowed` was built for, one layer up.

### `.dark .bg-white` took back the one white that was a decision (`--logo-ground`)

The utility layer repaints `bg-white` as the card colour in dark — a sensible net against a white
card in a dark theme, and it caught the bank tile, which is the one surface in this app that is
deliberately white in BOTH themes. A bank logo brings its own colour, drawn for a light ground; on
`--card2` in dark it sits dark-on-dark and most marks break. Measured before the fix: the ABN AMRO
mark on `#211B15`. The tile now uses `--logo-ground` (255 255 255 in both theme blocks, aliased as
`bg-logo-ground`), which the net cannot reach, and one component — `components/ui/bank-logo.tsx` —
carries the branch for both the accounts panel and the bank-connections card, because content
deciding the ground is one rule and two copies of a rule drift.

`check-token-literals` gained the PDF route and the print template as allowed literals in the same
change: their `#ffffff` is PAPER rather than a surface, and following a theme token there would
tint the sheet.

### An avatar on the ladder needs its ink chosen, not assumed

The transaction row's bubble takes its category's colour, which is where the ladder belongs. The
delivered mock puts `--on-accent` on every one of them — which reads on the two dark slots and
disappears on the two light ones (`--c3` #A88C5C, `--c4` #D8CFBC). Her own file shows the failure:
one avatar there has no fill at all and a near-white letter on it. So `MerchantLogo` picks the ink
from the fill's WCAG relative luminance instead of assuming one.

### Her stroke widths are on a different grid — multiply, do not copy

The delivered icons are drawn on **viewBox 16** with stroke widths of 1.3–1.5. The app ships
lucide, drawn on **viewBox 24**. Stroke width is in user units, so copying her number straight
across paints a third thinner:

|                      | at 15px | painted    |
| -------------------- | ------- | ---------- |
| her 1.3 on a 16 grid | 15/16   | **1.22px** |
| our 1.3 on a 24 grid | 15/24   | **0.81px** |

Both measured, from the account-menu case. `stroke16()` (`frontend/src/lib/icon-stroke.ts`) does
the conversion; `stroke16(1.3)` is 1.95. The failure mode is the expensive kind: the code reads as
if it followed the spec exactly, and every icon in the component is visibly lighter than the
design.

**Applied everywhere since 9 September 2026, and gated** (`check-icon-stroke.mjs`, in the design
gates and so in preflight). It read "not yet applied everywhere" from August until then, which was
true and is the reason the gate exists: a rule that is only prose regrows every time a component is
built beside an older one.

**1.40 is retired — there is one weight, not two.** `stroke16(1.4)` had reached 28 sites and five
lucide shapes carried a bare 1.4, and whether that was a missed wrap or a deliberate second weight
was put to her rather than guessed. Her answer of 9 September: _"een dikte die niemand kan aanwijzen
is geen dikte — het is een tweede getal."_ 1.30 against 1.40 on a 16px glyph is seven per cent,
which on a stroke of one and a half pixels is a rounding difference in the paint. All 33 sites went
to 1.30, and the gate now fails on either form of 1.4. **If such a glyph reads too light beside its
word, the answer is INK — put it on the sentence's ink instead of `text-subtle` — never a heavier
stroke.** The two chart primitives keep theirs: a drawn line sits on no grid, so it is neither a
missed wrap nor a retired weight. The other wrapped weights (1.5, 1.6, 1.7, 1.8, 2) are untouched —
her reason does not reach them, because 1.6 is 23% heavier than 1.3 and you can point at that.

### A glyph is 16 alone, or the size of the word beside it

Her ruling of 9 September 2026, and it is the euro-sign rule one step up (R-teken: a sign standing
alone is form; a sign beside an amount is type and shares its size). Two cases, and there is no
third:

| the glyph…                          | is…                              |
| ----------------------------------- | -------------------------------- |
| stands **alone**                    | **16px in a box of 24**, anywhere |
| sits beside a **word or a number**  | **that neighbour's size**         |

**The box does not get a vote.** _"Een doos die om een eigen reden groter is mag zijn glyph niet
meetrekken"_ — otherwise every control invents its own icon size and the system is gone. The Zen
pill is 26px because it is a control with a fill; its feather and stack are 16 because they stand
alone, and 16 in 26 leaves 5px of air where a 24 box leaves 4, which is meant to be invisible. The
sparkle in the header's alert pill stays 13 because the counter beside it is its neighbour, and it
moves when that moves — not because of the row under it, which was the reason it carried until this
ruling and had already expired.

### The header chrome row is one icon system

Her handoff of 20 August 2026. The row is **help · rule · reports · cards · theme · NL · Zen ·
avatar**, and everything in it is now drawn to one measure — and since #1090 (her placement of
20 September 2026, kept on the 21st) **the switch that covers the amounts stands beside the theme**,
in the same chip: 16px in a 24px box, the row's ink, the glyph the STATE — and since her build
letter of 21 September 2026 the glyph draws the act: a plate that slides over the plane the
amount stands on (`RowCover`, one of the row's own 16-grid shapes, stroke 1.3; the plane 11.2×9.2
at centre 8.0, the plate 2.6 wide parked left while the figures show and 9 wide slid across while
they are covered, its width moving on `--t-lade`); the struck eye left the row because it broke
the row's icon rules (a sign inside a sign, five shapes, the object instead of what you get), and
her four dots on a line fell on the way because at 17px they read as the card menu's ⋯ —
`aria-pressed` and the action as its name. A
switch and not a progress, so it belongs in the row that is the same on every screen — a privacy
state you must find in a menu misses its point while someone is looking. The moment lives in one
tab and not past a reload (`lib/amount-mask.ts`: a module flag, nothing stored), the formatters
in `utils.ts` cover every figure that goes through them (symbol or unit stays, the digits become
four dots, always four — `€ ••••`, `•••• mnd`, `••••/100`; four blocks until her build letter of
21 September 2026, which took the mass out and kept the count), the I18n provider redraws every
reader of `t` when it flips, and the palette carries the same switch as a command. The flip is
the one place an amount may move, and no exception to "figures never move" — the figure does not
move, it is covered: the digits go first (`--t-vinger`, `--ease-weg`), the dots come up after
(`--t-lade`, `--ease`), on the tabular figures only, widths untouched (A16); her staggered dots
want four elements per amount and the amounts are the formatters' strings, so this is the
fallback she named, the whole string at once; reduced motion changes the sign directly. Charts
keep their shapes and lose their scale; a figure a component prints by itself is the stated
boundary. Not built: a colour of its own for the dots — a formatter returns a string, and the dot
takes the ink of its figure, which is what her letter asks; the phone's switch is her phone design.

|        |                                                                                                  |
| ------ | ------------------------------------------------------------------------------------------------ |
| glyph  | **16px**, all five                                                                               |
| box    | **24px** square (4px of air around the glyph)                                                    |
| stroke | **1.30px painted** — own shapes `strokeWidth={1.3}`, lucide shapes `strokeWidth={stroke16(1.3)}` |
| ink    | `--c-text-muted`, hover `--c-text-primary`                                                       |
| gap    | 14px                                                                                             |

**16 is the ceiling on purpose**: it is the grid the five own shapes are drawn on, so at 16px they
paint 1:1 and nothing rounds. It is also a floor in practice — the first round shipped 13px in a
22px box and beside what were then two 32px circles (Zen, avatar) the glyphs disappeared. Since
22 August 2026 the avatar is the only one; the Zen toggle sits in this row's own 24px box. Larger
than 16 is possible but the box has to grow to 26 with it, and the row gets wider.

**The Zen toggle when it is ON is the row's one exception, and it is not a token.** Her revision of
25 August 2026 replaced its filled `--c-chrome` ground with a 1.5px ring in `#C2A25E`, a glow
(`0 0 8px 1px rgba(194,162,94,.45)`) and the feather in `#8A6D3A` — literal hex, the same pair in
both themes, on the owner's decision after she asked whether they should become a token first.
Measured on the header ground: the ring reads **2.14:1 in light** and 7.71:1 in dark, the feather
4.26 / 3.87, against 5.16 / 5.73 for the six neighbours — so in light the ring sits under the 3:1
this document sets for a control. Recorded here so the number is not rediscovered as a defect.

The counter above the row keeps its **13px** star and check. Those sit beside 11.5px and 13px text
and follow the text, not the button row.

Three rules decide what a glyph in this row may be: **at most three shapes** (a repeated pattern —
three bars, the sun's rays — counts as one), **one plane, no sign inside a sign**, and the glyph
draws **what you get**, not the object that contains it. Four shapes moved out of lucide into
`frontend/src/components/ui/row-icons.tsx` on that reading: an open book for help, three bare bars
for reports (the sheet around them said "file"), two unequal panes for the cards button (four equal
squares said "four things", not "arrangement"), and a half-filled circle for the theme's
follow-the-room state (a monitor draws the object, not the result).

**Those four are drawn on viewBox 16, so they must NOT go through `stroke16()`** — that helper
corrects a 24-unit shape, and applying it to a 16-unit one paints the stroke half again too thick.

Two exceptions are deliberate and both are stated in the code: the filled half of `RowContrast`
is the one place a fill belongs to the shape rather than meaning "switched on", because the
boundary between light and dark **is** the sign; and the row carries exactly **one** divider —
`1px × 22px` on `--c-border-strong`, never ochre (two short of the 24px box, so it reaches the
drawing rather than the edge around it) — because help is the only thing in the row that
changes nothing on the page. `header.tsx` used to say "no borders, no dividers, no box"; that
sentence covered a row where every control did the same kind of thing.

### Her complete header, 9 September — three shapes moved and one arrived

Her `Balance - kopbalk compleet` is the drawing the row is now built from, and it changed four
things. All of it is geometry on `viewBox 16`, so it lands in `row-icons.tsx` and nowhere else.

| glyph | was | is |
|---|---|---|
| `RowBars` | 4.4 → 11.6, baseline 12.2 | **2.6 → 13.4**, baseline 12.9 — "even breed als het boek" |
| `RowLayout` | two 4.8-wide panes, 1.2 apart, `rx 1.2` | **4.2 wide, 2.4 apart, `rx .9`** — at 1.2 two 1.3 strokes nearly meet and the pair read as one block |
| budgets | lucide `Mails`, a stack of two | **`RowEnvelope`, one** — "de envelop is er één in plaats van twee" |
| every glyph | mixed painted widths | **one 1.30 painted for all six** |

The bars were narrower than every other glyph in the row while sitting in the same 24px box, so
the button read as a smaller mark for no reason a reader could name. The envelope had been a piggy
bank (saving up), then a stack of two (messages); one envelope is the thing the screen is named
after.

### A lucide shape may not take the painted 1.30 raw — `check-icon-stroke.mjs`

**Measured 9 September: nine sites still did**, one of them inside the chrome row this document
already called settled at 1.30px painted. `stroke16()` has existed since August and
`design-system.md` said in the same breath that it was "not yet applied everywhere"; that sentence
is what a gate is for.

The failure mode is the expensive kind: lucide draws on 24 units, so `strokeWidth={1.3}` on a
16px icon paints **0.87px** — a third light — while a reviewer comparing the number in the JSX
against the number in the spec finds them equal.

**The gate tests the import plus ONE number**, and the number is measured rather than chosen:
`stroke16(1.3)` appears 49 times in this tree, so a lucide shape carrying a bare `1.3` is a wrap
that was missed. A first cut flagged any bare number and reported **79** sites — a `Check` at 2.2
is a weight for that icon at that size, not a missed wrap, and a gate that reports 79 good sites
is one somebody switches off.

Two things it must NOT report, and both would be the same bug from the other side: the `Row*` set
is drawn on viewBox 16, so its raw number is already the painted one and wrapping it would paint
half again too thick; and a Recharts `<Line strokeWidth={1.3}>` is a drawn line with no grid to
correct for.

**It reads a tag to its closing bracket**, which a first version did not — and that was found by
falsifying rather than by review: reverting a repair produced a green run because the element it
reverted was written across several lines, which most icons are. `stroke16(1.4)` has 28 uses and
four lucide shapes carry a bare 1.4; whether those are missed wraps or a second deliberate weight
is a question for the designer, recorded in the gate and deliberately not enforced.

### One anatomy for every right-hand panel

`frontend/src/components/ui/side-panel.tsx` — head (eyebrow? · title + answer? · exactly one
action slot · close · meta?), a body that is the only thing that scrolls, and a footer that
exists **only when the panel edits**: destructive left, gap, secondary, primary right. Five cases
run through it (accounts, budgets, subscription, transaction, password). The measured numbers and
their reasons are in the file's own header comment; the point of writing it down there is that
"the primary button stands on the right" is exactly the kind of rule that holds in three panels
and quietly breaks in the fourth, which is what the delivery found.

**Why no gate caught it:** `check-palette.mjs` reads exactly one ground, `--c-bg-surface`, and
says so in its own output ("the most generous ground"). The standing rule is seven grounds plus
the token's own `-soft` ground. Closing that gap is the real fix here, and it is tracked
separately because it will produce findings on tokens beyond this set.

## Report / PDF fonts

There are three live report renderers, not one:

| Path                              | Renderer                                   | Fonts                                                                                                                                    |
| --------------------------------- | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `/render/report-pdf`              | headless Chromium, the user's captured DOM | **two faces, both embedded**: Instrument Sans for running text and the footers, Newsreader for the cover title, the TOC and every amount |
| `/render/report-template`         | headless Chromium, a server-rendered page  | same                                                                                                                                     |
| the ReportLab annual exporter     | **retired with #734**, 12 September 2026   | (was DejaVuSans; the row stays so the table says where the third renderer went)                                                          |

The cover, table of contents, running header, both footers and the brand wordmark were
`"Segoe UI", Arial, sans-serif`; they are now the app's own stack — six declarations in
`frontend/src/lib/report-pdf-finish.ts` — which since ADR-0018 means Instrument Sans.

**Renaming the family alone would have been a no-op.** None of Segoe UI, Arial, Inter, Hanken
Grotesk _or Instrument Sans_ is installed on the renderer host — `fc-match` resolves them all to
DejaVu Sans, and the `balance` service user has no font directory at all — and
`/render/report-pdf` aborts all network egress, so no webfont can be fetched. The font therefore
travels with the document: `frontend/src/lib/report-font.ts` embeds it as a base64 `data:` URI
`@font-face`, and `data:` URLs are explicitly allowed through the egress block.

Verified rather than assumed, and re-run for every face this embed has carried. Ten digits at
100px, rendered under the same egress block:

| face                                           | `0123456789`                       | with `tabular-nums` | if the embed fails |
| ---------------------------------------------- | ---------------------------------- | ------------------- | ------------------ |
| **Instrument Sans** (2026-08-02, ADR-0018)     | **566.00px**                       | **600.00px**        | 500.00px           |
| Hanken Grotesk (2026-07-26, re-measured 07-27) | 560.00px — exactly 10 × 560/1000em | same                | 556.16px           |

Three separate numbers, so a failed embed cannot look like a success. Repeat this measurement if
the embed is ever changed again. The tabular column is new and is the one that matters now: the
proportional and tabular widths of the same ten digits differ by 34px at 100px, which is what a
report column loses if the declaration goes missing.

The four delivered families are installed for the account that runs the design harness only, and
`fc-match` as the `balance` service user answers `DejaVu Sans` for every one of them — so the
renderer's starting conditions are the ones this section assumes, and the swap changed one
embedded binary rather than anything on the box.

### The card head DOES reach the PDF now — the second face was embedded (2026-08-27)

> **This section used to say the opposite, and said so as a decision: "that is a change to the PDF
> pipeline, not a restyle, and it is not taken."** It was taken. Anyone reading the old text would
> revert a shipped, gated feature. Rewritten 2026-08-29 after a sweep of these documents found it.

The card anatomy's head is a serif 17px title, and on paper it is set in that serif. **A second
face is embedded**: `frontend/src/lib/report-font.ts` carries `NEWSREADER_WOFF2_BASE64` alongside
the sans, declares it as `"Newsreader PDF"`, and exports `REPORT_AMOUNT_FONT_STACK`. The cover
title uses it (`report-pdf-finish.ts`), and the finisher **fails the
render** when either face is missing from `document.fonts` rather than letting the page fall
through to a host serif.

The cost the old text refused is real and was paid deliberately: three base64 faces on every
document (two until 4 September; Lora 600 joined them for the cover wordmark, and for nothing
else — her cover ruling names the face, and a PDF that blocks network egress cannot fetch it). What bought it was #660 — measured on a real export, the printed report was set in the
WRONG face entirely while every unit test passed and `document.fonts.check` answered true, because
a rule elsewhere with the same family name could not load and the browser walked the stack down to
the host's sans. The answer to "a serif would appear and it would look deliberate" turned out to be
that the same is true of a sans.

`check-pdf-artefact.mjs` counts the faces in the produced bytes, which is the only check that
could have caught either defect.

Source of truth is `frontend/public/fonts/` — `instrument-sans-latin-wght-normal.woff2`,
`newsreader-latin-opsz-wght-normal.woff2` and `lora-latin-600-normal.woff2`, each SIL OFL 1.1 with
its licence alongside (`OFL-instrument-sans.txt`, `OFL-newsreader.txt`, `OFL-lora.txt`). To
regenerate an embed after replacing a woff2:

```js
// from frontend/
const b64 = require("fs")
  .readFileSync("public/fonts/instrument-sans-latin-wght-normal.woff2")
  .toString("base64");
// splice into INSTRUMENT_WOFF2_BASE64 in src/lib/report-font.ts
// (the Newsreader and Lora constants beside it the same way, from their own files)
```

**Take the instance the screen renders.** All three are next/font's own build output for the
declarations in `app/layout.tsx`, picked out of `.next/static/media` by their `unicode-range` —
the latin cut, u+00??. A different cut of the same family puts paper and screen fractionally
apart, which is the measurement ADR-0018 turned on. Lora's is 21,804 B.

The embed is **not** an infrastructure change and never was: `/render/report-pdf` blocks all
network egress and the `balance` service user has no font directory at all (`/home/balance` does
not exist), so the PDF has only ever seen the bytes that travel with the document. Swapping the
face is swapping one binary and two exported constants.

Two adjacent facts worth keeping: the report **body** uses a second non-brand stack
(`.report-builder-preview` in `frontend/src/app/globals.css`) — see Deferred — and
`backend/app/services/report_mailer.py`'s `Segoe UI, Arial` is the **email shell**, not the PDF.
Do not conflate them when scoping.

## Dates come off the local clock (gate 21)

**`toISOString()` narrowed to a day is the UTC day, not the reader's.** The conversion happens
before the string is printed, so in Europe/Amsterdam `.slice(0, 10)` returns YESTERDAY between
midnight and 01:00 in winter and 02:00 in summer:

```
new Date(2026, 8, 1, 0, 30).toISOString().slice(0, 10)   ->   "2026-08-31"
```

Eleven sites did it, and none of them looks wrong: each had a `Date` in hand and wanted the day
off it, which is exactly what the expression appears to do. What they produced inside that window
— a manual transaction opening with yesterday filled in, an asset valuation dated a day early, a
receipt carrying the wrong date in its own filename, a report dated the day before with a range
starting a month early, three twelve-month windows a month too long, and Veilig-om-uit-te-geven
naming the 30th as the end of a 31-day month.

**Use `toIsoDate(d)`** from `lib/utils.ts`, which builds the string from the local year, month and
day. A bare `toISOString()` with no slice is correct and is not flagged: a full UTC timestamp is
the right thing for a log line, an `at:` field or a React key.

`frontend/scripts/check-local-dates.mjs` enforces it under `npm run design:check`, the preflight and CI (#1592).
It cannot see a UTC date assembled across two statements, and it says so on every green run.

**Nor the browser's calendar (#1834).** Since #1799 "today" is the installation's day, in its
zone: `installationToday()`, `todayIso()` and, for an instant, `instantIsoDate()` in `lib/dates`.
`daysUntil` took its today from a parameter defaulting to `new Date()` and read the target off the
browser's calendar, and the investments card asked `new Date().toDateString()` whether a
valuation was today: a reader in another zone than the installation was a day off around
midnight. `daysUntil` now counts from `installationToday()`, dates a stamp in the installation's
zone (a naive one through `utcStamp`) and a "YYYY-MM-DD" as the day it names; the card compares
the day its `last_valued` wall time names with `todayIso()`. The gate flags both shapes — `new
Date()` read at once as a day (`toDateString`, `getFullYear`, `getMonth`, `getDate`, `getDay`)
and a parameter defaulting to `new Date()` — in a new place; the files that did it before the
rule stood in its `KNOWN` list with their count, which only shrinks (a count above what the file
holds is refused too). It has been empty since #2157: the stale lines on and under a card, the
activity list's "today" and the account menu's year read the installation's day too.

**The phone and the cards too (#1992).** The phone's period picker, its dashboard, its cards and
its Reports, and on the desktop the spending pulse, the subscriptions card, the trend cards and
the subscription drawer took their day, month and year from `new Date()`, mostly kept in a name
and read further down, so a browser in another zone stood in another month at the turn of it. They read
`installationToday()` (or `todayIso()`) now. The gate follows such a name to its next declaration
and flags it when it is read as a day before that; it also flags a date-fns boundary or getter of
`new Date()` (`startOfMonth(new Date())`, `getMonth(new Date())`) and date-fns' `isToday` and its
siblings, everywhere but `lib/dates.ts`. The date pickers and the notification matrix's forecast,
found by the wider gate, stood in `KNOWN` until #2118: they open on, mark and count from
`installationToday()` now, and left the list. It cannot see a held `new Date()` handed to a helper
that reads the day, and it follows a name by its spelling, not its scope.

**The budget month, the salary cycle and the cancel-by count too (#2108).** The Budgets screen
opened on the browser's month and counted its day, its "back to" segment, the line under the board
and the pill clause took the running month from the browser, and so did the dashboard's Budgets
card and the salary cycle's running month; the subscriptions' cancel-by badge counted its days from
`Date.now()`. They read `installationToday()` now, and the badge counts with `daysUntil`. The gate
flags a fresh `new Date()` handed to `monthKeyOf`, `monthState`, `monthStanding` or `currentCycle`.

**The shapes the gate did not read (#2118).** A `new Date()` held under a `: Date` annotation, in a
`useMemo<Date>` or in a `useState` (`const [now] = useState(() => new Date())`) went past it, and so
did one handed to date-fns' `isSameDay` or to `toIsoDate`. It follows the first three to their reads
and flags the last two at once; none stood in the tree when it learned them.

**A stamp from the server is UTC without saying so (#1534).** An account's `last_synced` and
`updated_at` arrive naive (the columns hold UTC and the schema adds no zone), so the same window
opens from the other side: the first ten characters of the stamp are the UTC day, and `new Date`
on the bare string takes it for local time. Read it through `utcStamp()` in `lib/utils.ts`, which
gives a bare date-time its `Z`, and take the day with `toIsoDate`. The gate above cannot see this
shape: it looks for `toISOString()`, and a naive stamp never passes through one.

`formatDateTime` and `formatRelativeTime` do this themselves for a string (#1379): sessions,
passkeys, API keys and the report archive and versions hand them naive UTC, and the session in use
read "2 hours ago" in Amsterdam summer time. An API key's `expires_at` is naive UTC too, and the
list compares it with the clock through `utcStamp` (#2118): parsed bare, a key showed Expired up to
two hours before the server stopped taking it. Two stamps they are shown are the exception, LOCAL
wall time without a zone: a crypto wallet's `last_synced_at` and an investment's `last_valued`
(the backend writes `now_local()` without its zone). Their screens (the wallet row, the
investment row and the investments card) parse the stamp themselves and pass the `Date`, which the
formatters take as it is. A test that must see the difference on a runner in UTC
uses `parseBareStampsInAmsterdamSummer()` from `src/test/reader-clock.ts` and compares a naive
stamp with the same stamp written with its `Z`.

## "The last N months" has one definition

**A span carrying the word MONTHS is made of WHOLE months** — her ruling of 13 August, after
Vermogen's drawer was found labelling its span from the two endpoints of a window that started
"the same day last year". That window is eleven whole months and two halves: not thirteen, not
twelve, a period that cannot be said in months at all, under a label that says it in months.

Counted across the board at the time, one phrase had **four spellings landing on three lengths**:

| length                    | sites                                                                                                               |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| 12 whole months — correct | the period-picker hook, the dashboard's picker, the report builder's, Inkomsten versus uitgaven, the phone's picker |
| 11 whole + 2 halves       | Vermogen's drawer, the phone's reports frame                                                                        |
| 13 whole months           | both phone dashboard cards — under a head reading "Laatste 12 maanden"                                              |
| 90 / 180 / 365 days       | the report tab's net-worth frames, under buttons reading "3m", "6m", "1y"                                           |

The correct ones were the same four lines copied verbatim in three files, which is how the others
drifted: there was nothing to drift _from_. **`lastWholeMonths(n)`** in `lib/utils.ts` is now the
only definition; six tests in `utils.test.ts` pin the three wrong lengths so a fifth spelling
cannot arrive quietly.

Not every month window is one of these: a single CLOSED month has its own end date, and a budget
average over three FINISHED months deliberately excludes the current one. Those keep their own
arithmetic and say why.

## One source, or the relationship is only prose

Three separate repairs in this programme turned out to be the same repair, and naming the shape is
worth more than any one of them.

**Where several values are readings of ONE value, express the one and derive the rest.** Written out
as siblings, their shared origin exists only in the prose next to them — each is independently
capable of being right, so nothing can be wrong until two of them disagree, and by then the question
"which is correct" has no answer left in the code. Derived from a single source, they cannot
disagree, because there is nothing to disagree with.

| the one value                           | what was derived from it                                            | what the sibling form cost                                                                                          |
| --------------------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `--orb-n`, registered with `@property`  | the shadow's length, its blur, the halo's radius, the plate's light | four transitions that could slide against each other, and a gradient that cannot interpolate at all                 |
| `--t-*` in `globals.css`                | `check-motion-ladder.mjs`'s idea of the ladder                      | the gate held its own copy, so deleting a rung left its call sites naming a token that no longer existed            |
| `globals.css` tokens                    | `src/lib/colors.ts` (`check-color-mirror.mjs`)                      | two palettes, one of which is nobody's                                                                              |
| `--orb-box`, one whole shadow per state | the orb's rest, hover, press and mark                               | a rim from a variable and an inset from the rule — so the press state carried no drop at all, and nothing missed it |

The second and third are the same move applied to a CHECK rather than to a value, and that is the
part worth generalising: **a gate that remembers what it is checking is a second source.** Reading it
back from the thing it guards is what makes deleting the thing a finding rather than a silence.

The fourth is about neither a value nor a check but a STATE, and it is the quietest of the four:
**composing at the point of use is a second source too.** The orb's press state took its rim from
`--orb-rim` and its inset from the rule that used it, so the two halves of one appearance were
authored in different places — and the half nobody wrote was the drop, which simply was not there.
A state assembled from parts can be HALF right, and half right is the condition that does not
announce itself: there is no disagreement to find, only something absent. One whole value per state
cannot be half anything.

Where a second copy is genuinely unavoidable — framer-motion needs a JS number and CSS needs a token,
and a `getComputedStyle` per mount is a layout thrash for a constant — the copy is made safe by
mirroring it in a gate. A copy that is checked is a cache. A copy that is not is a second opinion.

**AND THE INVERSE CASE, which has its own handling.** Everything above is about values with a
shared origin, where a disagreement is findable because there are two things to compare. Some
values have only ONE source, and there the same discipline points the other way.

`baan()` could take its measures from Veilig, where the class was already drawn correctly — the
spec and a working card agreed, so a third card that differed was a defect and could be fixed on
the spot. `deel()` had no such card: Beleggingen and Inkomstenbronnen had the separation but no
resting size, Trends had neither, so the designer's text was the only source there is. Nothing
can be checked against it.

The owner's ruling for that case, and it holds for any single-sourced value: **if something in it
does not add up, report it as a QUESTION rather than treating it as a deviation.** A deviation is a
claim that one of two sources is wrong, and it needs the second source to be worth making. With one
source, an implementer who "corrects" it has quietly replaced the spec with their own reading and
left no trace that a choice was made. Ask, and the answer becomes the second source.

The limit is worth stating too, because it was tested this round: the source has to be IN THE TREE.
Pointing a gate at the designer's own files would guard one more direction and make a fresh clone or
a CI runner fail on a path that is not theirs to have — a worse failure than the drift it prevents.
Her files are an opinion; `globals.css` is the fact, and a gate guards facts. If that direction ever
has to be closed, the route is to take her ladder into the repo as a committed file, not to reach
out of it.

## Measurement discipline

**A meter must predict something you can check independently, or it is measuring itself.** Four
times in one programme the instrument was the finding and looked exactly like a finding about the
product: a screenshot exposure shorter than a chart's entrance animation, which photographed a plot
a fifth of its width while every DOM measurement read full; a gate that ran green its whole first
life because three separate faults kept it from ever seeing the bug it was built for; a
jump-detector whose threshold could not tell a steep curve from a discontinuity, so it reported an
ease-out's opening frames as a defect for two rounds; and a figure's own self-check that CONFIRMED
a shipped € 0,00.

That fourth one is the sharpest, because the instrument was the last line of defence. Every traced
figure carries a `DerivationTrace.recomputes()` that re-applies the operation to the inputs and
compares. Re-applying it to a withheld amount yields `NaN` — and the clamp that followed,
`max(self.min_result, expected)`, is `0.0` for `max(0.0, nan)`. So an unanswerable recomputation
became a clean zero, which then agreed with the shipped zero to within `MONEY_EPSILON` and passed.
The mechanism built to catch exactly this class of lie was the one that ratified it.

The general shape, and it is worth carrying beyond this codebase: **a verifier that shares an
arithmetic weakness with the thing it verifies cannot see that weakness.** `NaN` survives `sum()`
but fails every comparison, so both the producer and its checker absorbed it the same way and
agreed. Ask of any new check what it would do with an input the code cannot represent — not just
with a wrong value.

**A fifth, and it is the cheapest to reproduce: a gate that cannot say WHY it passed.**
`check-amount-tabular` reads a six-line window around a rendered amount and looks for an element
carrying `tabular`. The phone's forecast delta line has never had one — it was being discharged by
the `<Amount>` block three lines above it, which prints a different figure entirely. Green for its
whole life, for a reason that had nothing to do with the line it was green about. Adding two
comment lines pushed the amount past the window and the gate went red, which is how anyone found
out.

Same form as the shape-line probe that measured to a wrapper instead of to the card edge: a
proximity heuristic reports a RELATIONSHIP it never actually established. The tell is that the
result carries no evidence — "this line is protected" and "some protected thing is nearby" are
different claims, and a window cannot tell them apart. Where a gate matches by nearness rather
than by structure, it should name the element it matched on; a pass that cannot cite its own
reason is the same class of answer as an identity that reconciles because one term was derived
from the other two.

That makes five in one week where the OUTCOME was right for the wrong reason — the 17px seat that
was 16 + 1 border while its rule never applied, the padding that never held for a frame, the
jump-detector that could not separate a curve from a discontinuity, the growth identity that
reconciled by construction, and now a gate reading its neighbour. The pattern is not carelessness;
it is that a correct result is not evidence of a correct mechanism, and only the mechanism
survives the next change.

**An eighth, and it is the cleanest of the set, because the meter caught itself.**

Chasing the Zen return, a property-level frame probe was written to find what changed on the frame
two cards jumped in. It gave a clean, quotable answer: the collapsing track went from `0fr` to
`525.438px` in one step, with no value in between — the return never interpolated. Everything
about that reading was consistent, and a fix was written on the strength of it.

Then the control: run the same probe against `HEAD`, which does not have the change. It reported
the block already fully open at 13ms, never moving. One step on BOTH variants — so the probe could
not show a working transition, and therefore could not have shown a broken one. Its answer was a
property of the probe.

**An instrument that cannot demonstrate the working case cannot diagnose the failing one.** That is
the whole of it, and it is the cheapest check in this document: before believing a measurement,
point it at something you already know is fine and confirm it says so. It costs one run. Both
attempts before this one were tuned against readings nobody had done that for.

The probe was deleted rather than left in the tree. A broken instrument that is merely known to be
broken is still an instrument somebody will pick up — and this one produced confident, specific,
wrong numbers, which is the kind that gets quoted.

**A sixth, and it widens the family: the instrument can be a PICTURE.** The copilot's breakdown
ring withholds every percentage as soon as one slice cannot be converted — a share of a total
nobody knows is not a share, and that part was right. The ring itself was still drawn, and
Recharts simply omits a null slice: the remaining segments close the gap and fill the circle. So
the figures correctly said "unknown" while the shape said, plainly and without a word, "these are
all of it".

A reader does not audit a breakdown by adding the numbers; they look at whether the ring closes.
The instrument they check the total WITH was the thing that was lying, and it outranked the honest
figures beside it, because a picture is read before text and believed harder. Same structure as
the growth identity reconciling by construction — a completeness that is guaranteed by how the
thing is built rather than by what it measured — but rendered in a shape instead of in three
numbers, which is why it survived a round in which the numeric half was explicitly fixed.

The general rule: **a form that always looks complete cannot report incompleteness.** A ring, a
stacked bar summing to 100%, a waterfall closing on its total, a progress arc — each is a closed
shape by construction, so it has no way to say "a piece is missing" and will instead redistribute
silently. Where the data can be partial, either the shape is withheld whole or the gap must be
drawn as a gap. Never let it re-proportion.

**A seventh, and it inverts the direction: a GUARD that was silent for the wrong reason.** The
first six were an outcome that was right while its mechanism was not. This one is a check that
said nothing — and the consequence runs the other way. With the six, something looked wrong and
was fine; here something looked switched off and was switched on, watching the wrong thing.

The Bash STOP-guard resolves a relative path against the repo root. The Bash tool's working
directory SURVIVES between invocations, so after one `cd frontend` every later command arrives at
the hook with no `cd` in its text at all, and `src/components/…` was judged as `<repo>/src/…` —
which does not exist and matches no rule. Six protected files were rewritten through it. What
makes this the clearest evidence of the whole set: **the guard was demonstrably awake.** It
refused a read-only probe naming the same file as `frontend/src/…` minutes later. A silent gate
can always be argued to be a passing gate; one that visibly refuses in the next breath, while
having missed six writes, cannot.

The general form, and it is wider than paths: **a check that matches on a normalised form of its
input is blind to every input that does not arrive in that form.** The normalisation is where the
assumption hides, and the caller is the one who chooses the spelling — so any gate matching on
something the caller writes (a path, a name, a header, a MIME type, a URL) has this shape. Silence
from a matcher is not evidence of safety: a miss and a match look identical from outside. Make the
unknown case refuse, and prove it with an input in a spelling the check did not anticipate — the
planted fault for this one is exactly that, the same write from a subdirectory and from the root
(`.claude/hooks/test_guard_protected_paths_bash.py`).

**And a second form under it, which the first sentence does not reach.** The hole was not a
spelling the hook failed to recognise — it was a STATE it failed to carry. The hook already
tracked `cd`; it simply reset its working directory to the repo root at the start of every
command, while the shell it guards keeps that directory between them. It knew how to follow a
`cd`. It forgot that it had followed one last time.

So: **a stateless check in front of a stateful system is wrong whenever the state is what decides
the answer.** Nothing is malformed and nothing is unanticipated — each command is judged
perfectly, against a world that stopped existing one command ago. It is the harder of the two to
see, because every individual decision is defensible and only the sequence is wrong; and the
harder to test, because a single-input test suite cannot express it at all. The question to ask of
any guard, linter or validator: _what does the thing I am protecting remember that I do not?_ Where
the answer is "something", either carry that state or refuse across the whole range it could take
— which is what this fix does by judging every base the path could have been written against.

**The limit this exposes in our own testing, stated because it is a boundary rather than a bug.**
Every test in this repo feeds ONE input and checks ONE answer. A defect that only exists in a
SEQUENCE — the second command judged against the first command's world — cannot come out of that
shape at all. Everything found on that side this week was found by hand, and the planted fault
that now locks it works because it was written by hand as a PAIR: the same write, two spellings,
two answers. That is a person paying attention, not a mechanism, and attention does not scale to
the next gate somebody writes.

Nothing follows from this today except knowing it. Where a check guards something with memory, the
honest position is that our suite does not cover the sequence and a reviewer has to.

What settled the third one is the test worth keeping. After the metric was corrected to require
still neighbours, the two directions of the Zen transition reported **identical** numbers — and a
symmetric transition ought to be symmetric. The meter earned belief by predicting something that
could be checked without it. Before trusting a new measurement, ask what it implies that you can
verify another way; if the answer is nothing, it can only agree with itself.

**Two values that cancel never read as fragile — which is what makes them dangerous.** A number can
be correct because two others happen to offset each other, and nothing at the site says so: each
value looks deliberate, the result is right, and the arrangement survives every reading. It falls
over the moment anyone touches one of the two, and then the damage appears somewhere the edit did
not.

Measured twice in one round, on the same board:

- Vermogen's resting seat measured **17px** because the card's bottom padding is 16 and its border
  is 1. The rule that was supposed to set 17 — `padding-bottom` on a `:has()` selector — had lost a
  specificity tie and never applied for a single frame. Right answer, dead rule, and only planting a
  fault on the LIVE rule exposed it.
- The month axis sat **13px** under its chart because its `-mt-[4px]` was tuned against the card's
  own `gap-[17px]`. Wrapping the chart and the axis together to mark them as one shape removed that
  gap, and the negative margin became the whole distance — the months rode 4px up into the plot.

The tell in both cases is a magic constant that only makes sense next to another one it never
mentions. Where a value is arrived at rather than chosen, say what it is arrived at FROM: a comment
naming the pair costs a line, and it is the only thing that turns "13" back into "17 less 4" for the
next person to move either.

**A gate that has never been red measures nothing.** Every new gate in this codebase now has to be
run against a planted fault before it is trusted, and the requirement comes from a gate that passed
its whole first life green while blind to the one bug it was written for. `check-specificity-tie.mjs`
carried three faults at once: it scored `:has()` a class too heavy, so the pair it existed to catch
never compared equal; it treated `.card` and `.card:has(…)` as different subjects, so the pair was
dropped before specificity was even reached; and it compared property SPELLINGS, so `padding-block`
and `padding-bottom` — the same declaration seen from two sides — shared nothing. Each fault alone
was enough to keep it silent. Green told us nothing, and would have gone on telling us nothing.

Planting the fault is cheap and it is not optional: write the gate, break the thing on purpose,
watch it go red, then put the thing back. A gate whose failure path has never executed is a
statement of intent, not a check — and it is worse than no gate, because it is believed.

**A finding is not an inventory.** Begrotingen was reported as having no card-level shape, on the
strength of a careful trace: its three bar groups are all row-level, and following the `CardDetail`
nesting showed two of them leave in rest and the third sits in a drawer that closes. Every step of
that was correct, and the conclusion was worthless — the card's actual shape is a summary strip
forty lines further down, drawn as `h-[3px]`/`h-[8px]` on a span with `<i>` children, which the
search pattern (`h-[4px] rounded`) could not match. A correct analysis of the wrong element reads
exactly like an answer.

The failure is not in the measuring; it is in treating the first thing found as the only candidate,
so an absence in one pattern became a statement about the card. The habit that fixes it is cheap:
search until the search itself is exhausted — several patterns, or the enclosing component read
whole — or report what was actually established, which is "I found one candidate", never "there is
one". The same check applied to the rest of that round found four more shapes already built where
they had been scoped as new work.

**The card was never too small; the wrapper stopped pushing back.** Vermogen's footer line rendered
cut through the middle of its letters, and every reading from outside pointed at the card's height —
it sits on `align-items: stretch` (R20) and cannot shrink, so something must have been added. Nothing
had been. The cause was one inverted boolean two components away: a detail wrapper that should have
been `overflow: visible` when open was `overflow: hidden` always, and **`overflow: hidden` makes an
element a scroll container, whose automatic minimum size is `0` instead of its min-content height**.
The wrapper became freely shrinkable, absorbed its share of the card's overshoot, and clipped its own
text. Both of the obvious readings — "the text is too long", "the card is too short" — were wrong,
and neither could have been settled by looking. The lesson is narrower than "measure": a layout
defect can live in a property that is not about layout, and `overflow` is the one that most often
does, because it silently changes what an element is allowed to refuse.

Two numbers in this programme were confidently wrong before anyone caught them. Both were wrong in
the same direction — they made a situation look worse or better than it was — and neither was
caught by re-reading the reasoning, only by re-running the measurement differently. Recorded
because the failure mode repeats.

**1 · A stale hex makes a real finding look like a different one.** The headline accessibility
finding was `income`/`expense` at ΔE 1.8 under protanopia. `expense` was later softened from
`#b5786b` to `#ac7d72`, and the pair now measures **2.7** — but the old figure survived in this
file, in ADR-0017, and in the rationale header of `check-amount-sign.mjs`, the gate whose entire
justification it is. The document even contradicted itself: its own gated-pairs table already said
2.7. The cause is structural — `check-palette.mjs` reads the shipped tokens directly (so it can
never validate a stale copy), which protects the code and leaves every hand-written number free to
drift. **When a token changes, grep the hex, not the concept.**

**2 · Counting a tool's output by the wrong field overstates it 5×.** Surveying what
`eslint:recommended` would catch (it is not enabled — `next/core-web-vitals` and `next/typescript`
do not extend it) the first run reported **17** violations, including `@next/next/no-img-element`
and `react-hooks/exhaustive-deps` — rules the survey config demonstrably does not define.

Those are not violations. When a source file carries an inline `eslint-disable` for a rule the
running config does not know, ESLint raises `Definition for rule 'X' was not found` **as an error
carrying that rule's id**. Counting `ruleId` without reading `message` folds those in. 14 of the 17
were that; the real answer is **3**.

Two habits fall out, both cheap:

- Prove the isolation before trusting the number — `--print-config` on one file reports exactly
  which rules are active (61, no `@next/*`, no `react-hooks/*`).
- A finding whose rule _cannot fire_ under the config you are running is a diagnostic about your
  setup, not a result. Read `message`, not just `ruleId`.

Same shape as the magenta button: every individual check passed, and nothing asked whether the
number meant what it appeared to mean.

**3 · "18% dot gain" names more than one curve — and which one is right is still open.** The print
figure is quoted across the brief, ADR-0017 and this file as **1.68:1** for Papier. The designer's
log quotes per-pair print numbers for her candidate ladders using, she says, the same method.
Fitting candidate tone-transfer curves against every published number identifies which
implementation produced which log:

| Curve, applied to ink coverage `a = 1 − Y` | Papier, worst pair | Reproduces                                                 |
| ------------------------------------------ | ------------------ | ---------------------------------------------------------- |
| sine — `a' = a + 0.18·sin(πa)`             | **1.68**           | this repo's figures                                        |
| parabola — `a' = a + 0.18·4·a·(1−a)`       | **1.64**           | **all twelve** of the designer's per-pair figures, exactly |

Both peak at 0.18 gain on the 50% patch, so both answer to the name. **That the parabola reproduces
her twelve numbers establishes which curve she runs — not that it models a press better.** Which
one predicts real ink on real paper is an empirical question and nobody here has measured a print;
adopting one because it arrived second, or because it explains the other party's log, would be
settling an empirical question by deference. So it stays open.

What follows regardless:

- The print number carries **~±0.04 of model uncertainty**. Treat it as approximate — do not read
  it to two decimals, and do not build a pass/fail on a margin narrower than the spread.
- **Never restate a print figure without naming the curve.** A bar computed one way and a candidate
  the other is not a comparison, and that is what was happening across two logs for a whole round.
- Every conclusion drawn so far survives either choice: the interesting gaps here (1.68 vs 1.00 for
  the palette Papier replaced) are an order of magnitude wider than 0.04.
- To close it: ask which curve, and on what basis. If neither side has a press measurement, pick
  one for comparability, record that it was chosen for comparability rather than fidelity, and
  leave the question open in the text.

**4 · A compensating channel that has not been measured is not a compensating channel.** When the
categorical ladder came in under the normal-vision floor, the case for lowering it was that two
relief channels had been built since the floor was set — the texture channel and direct labelling —
so tone no longer had to carry the burden alone. The reasoning was sound in shape and wrong in both
particulars, and measuring took about an hour:

- **Texture removes separation rather than supplying it.** A pattern is mostly ground; hatch renders
  at 56.4% effective tone coverage and stipple at 36.1%, so two slots sharing a texture are drawn
  toward the paper and toward each other, at 53% and 33% of the solid ΔE. There are 45 same-texture
  adjacent-tone pairs among the built-in categories alone. The channel argues for a _higher_ floor.
- **Direct labelling barely exists, and where it does it is the one surface that needs it most.**
  Ten files mount a chart surface and none of them puts a `LabelList` on a Recharts mark — the
  relief that ships there is a legend, and for textured marks that legend carries name and order,
  not colour (defect 18). The exception, since #726: the PRINTED money flow labels every mark in
  place — the amount directly above each column and the name directly beneath it, and each segment
  of the income bar the same. That is not Recharts; it is her drawing, built. **It matters to this
  argument because paper is where a reader cannot hover**, so the surface with no fallback is the
  one that now carries the label. Sentence corrected 2026-08-29; it read "does not exist" and was
  load-bearing for §4's refusal of a lower tone floor.

This is the same failure as assuming a gate enforces what its name suggests, moved one level up:
there, an assertion was trusted without reading it; here, a channel was credited without measuring
it. Both feel like knowledge and neither is. **Before trading away a floor because something else
compensates, measure the compensation** — and measure it in the direction it actually acts, because
this one turned out to have the opposite sign to the one everybody assumed.

**5 · A brief that carries a passing measurement and an open design question asks for two
different things.** The feedback that went out after §4 was measured contained, in the same
section: (a) the proof that the shipped ladder clears every floor all-warm — 15.9 normal, 13.2 CVD,
`--c3` at 3.17:1 — and (b) a request for "the best warm four-colour palette, chosen by eye."
Those are not compatible instructions. (a) says _nothing needs to change_; (b) says _design a new
one_. The reader reasonably acted on (b) and re-cut the whole ladder.

It was made worse by a factual error in the same request. The warm bands were listed as
**30–45 · 74–95 · 140–165**, which are the _theme's_ bands — but the ladder's own hues are H158,
H145, H80 and H86, so it has never used 30–45 at all. That band holds exactly five tokens, all of
them `expense`/`danger`, and at high lightness it is where salmon and rose live. So the brief did
not merely permit a hue outside the identity; it enumerated one, and the round came back with pink
tones. Entirely predictable from what was written.

Two rules, and the first is the general one:

- **Ask for a correction or ask for a design — never both in one document.** If a measurement in
  your own text says the thing passes, the accompanying request is a _constraint to conform to_,
  not a brief. Name the specific slot and the specific defect, or say plainly that this part is
  closed.
- **Quote a vocabulary at the scope it applies to.** A theme-wide hue list is not a categorical
  palette's permitted range, and pasting the wider one into the narrower question silently widens
  the question. Where a band is off-limits, say which role owns it — "30–45 is `expense`/`danger`"
  stops a search that "30–45 is warm" invites.

This is why the four Papier tones are now written into
[palette-brief.md](palette-brief.md) as **fixed input** with their measurements, rather than as
context around an open question. The same inversion worked when Papier was first pinned: state the
settled thing as settled, and the open work moves to where it is actually needed.

The pattern across all five: a number, a curve, a gate, a channel or a _scope_ was **named** rather
than **checked**. A measurement is a value plus a procedure; a safeguard is a claim plus a test; a
request is an ask plus the boundary it applies to. Quoting the first half of any of them is how two
people end up confidently working on different problems.

## Known defects, not yet fixed

> **EVERY ROW HERE CARRIES ITS MEASUREMENT, or it does not belong in the table.** Swept
> 2026-08-29: two rows described nothing. One named a line number that was 50 lines off on the day
> it was written; the other was never true at all — at the very commit that wrote it, the only hit
> in the tree was inside a test asserting the class is _not_ used. A row in this table reads as an
> instruction to whoever picks it up, and they cannot refute it without redoing the work you did
> not do. Write the grep, or do not write the row. Rule in
> [working-practice.md](working-practice.md).

Found by auditing this document against the code on 2026-07-26. **None is a regression from the
ADR-0017 work** — all pre-date it or sit beside it — but they are recorded here rather than
discovered again. Each needs a decision, not a mechanical edit.

| #      | Defect                                                                                                                                                                                                                                                                                                                                             | Evidence                                                                                                                                                                                                                                                                                                                                                                                             | Why it needs a decision                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1      | ~~`btn-danger` is **not defined anywhere**~~ **GONE — the class is used nowhere (verified 2026-08-29; last use removed in `a2087cff`, #371). The line reference `:198` was wrong when this row was written: it was `:248`.**                                                                                                                       | ~~used at `settings/sections/bank-connections.tsx:198`; `globals.css` defines only `.btn-primary` and `.btn-ghost`                                                                                                                                                                                                                                                                                   | The confirm-disconnect button has shipped with no danger styling since the first frontend commit. Define the class or use the `confirm-dialog` pattern                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| 2      | `success` is not a token                                                                                                                                                                                                                                                                                                                           | `text-success` / `bg-success` used 3× (`notification-matrix.tsx:289`, `bank-connections.tsx:41`); absent from `tailwind.config.js`                                                                                                                                                                                                                                                                   | The error branch is styled and the success branch silently inherits. Use `income`, or add the alias                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ~~3~~  | ~~`text-brand` bypasses the text/fill split~~ — **FIXED**                                                                                                                                                                                                                                                                                          | was `colors.brand` → `--c-accent` at **3.33–4.21:1** across all six light grounds it actually renders on (worst `bg-brand/20`, best `bg-bg-surface` — even the best failed). `textColor` overrode `accent` and `danger` but not `brand`, a pure alias of the same colour                                                                                                                             | Closed by adding `brand` to `textColor` (→ `--c-accent-text`), plus one site swapped from an ad-hoc `bg-brand/20` to the `bg-brand-soft` token. Now **4.68–5.63:1**. Dark was never affected — there `--c-accent-text` **is** `--c-accent`. **Lesson: an alias that shares a colour must share its role split**, or the fix covers half the call sites and reads as closed                                                                                                                                                                                                               |
| ~~4~~  | ~~Dark `text-income` renders as accent~~ — **FIXED, both halves**                                                                                                                                                                                                                                                                                  | The override, the settings scope's warm `bg-income-soft` and the `[class*="bg-income-soft"]` exception are all DELETED from `globals.css`, and both entries are gone from `check-css-overrides.mjs`. `--c-income` (132 169 146) was always her `--pos` #84A992; only the rendering diverged. The designer was asked which wins and ruled for her value, so dark positives are sage at all ~159 sites | AA improves rather than holding — 5.48:1 on the income-soft pill and 7.10:1 on a card, against the override's 4.26:1 and 5.52:1 — and the ΔE half closes with it: dark income no longer renders byte-identical to accent, so the figure the palette gate prints is now the colour a pixel takes. The uniformity note is moot: with no override there is nothing for `hover:text-income` or the `text-income/70` sites to escape                                                                                                                                                          |
| 5      | `colors.ts` dark `subtle` drifts from its CSS token                                                                                                                                                                                                                                                                                                | `#9a8c72` vs `--c-text-subtle` `#6e6454`, ΔE 13.8 (light is byte-identical)                                                                                                                                                                                                                                                                                                                          | `subtle` is the category colour for `cat_cash` and `cat_uncategorized`, so those series render 0.14 L lighter than the text beside them                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| 6      | `--c-danger-fill` is dead                                                                                                                                                                                                                                                                                                                          | defined in both themes, zero call sites; the destructive button uses `bg-danger`                                                                                                                                                                                                                                                                                                                     | Point the button at it or delete the token and its Tailwind entry                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| 7      | The **icon** half of `.state-error` never renders                                                                                                                                                                                                                                                                                                  | all 21 `Toast` usages and the 3 direct sites pass string children, so `.state-error > svg` and `.state-error strong` can never match                                                                                                                                                                                                                                                                 | The border, the `--c-danger-soft` fill, the radius, the padding and `font-medium` all ship — only the icon and the coloured `strong`/`b` lead-in do not. Put the icon in the primitive, or drop it from the rationale                                                                                                                                                                                                                                                                                                                                                                    |
| 8      | At least **three** dark pairs collide, ungated                                                                                                                                                                                                                                                                                                     | tightest is `--c-expense` ↔ `--c-accent` ΔE 5.22 (deutan 4.99); then `--c-danger` ↔ `--c-transfer` 5.91 (4.55); `--c-danger-text` ↔ `--c-info` 5.71 (2.72)                                                                                                                                                                                                                                           | 5.9 is precisely the number ADR-0017 calls the shipped defect for expense↔danger. Fixing this needs more than a `SEMANTIC_PAIRS` entry: `check-palette.mjs:183` hard-codes which tokens it parses, and `--c-accent` / `--c-info` are not among them                                                                                                                                                                                                                                                                                                                                      |
| 9      | No gate asserts **text-role contrast**                                                                                                                                                                                                                                                                                                             | `check-palette.mjs` checks WCAG only for `--c1..--c4` vs surface, and only as a note                                                                                                                                                                                                                                                                                                                 | The 5.01:1 / 4.91:1 AA claims that justify the whole text/fill split are comment-only                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ~~12~~ | ~~Light `text-income` below AA~~ — **FIXED**                                                                                                                                                                                                                                                                                                       | `--c-income` `#5f8068` on `--c-income-soft` `#ebefea` = **3.78:1**; on the plain card **4.36:1** — the value `design-system.md`'s own token table records without flagging                                                                                                                                                                                                                           | Closed by `--c-income-text` `#30664e` (L 0.466, C 0.070, H 163 — inside Papier's sage cluster, at the chroma ceiling), wired via `textColor.income`. Worst ground now **5.72:1**. The MARK keeps the recognisable sage green; only the TYPE steps down. Dark needed no split — it already cleared 5.48–7.54:1 — exactly as `--c-accent-text` behaves there. **This is why ADR-0017 decision 9 exists: the danger split shipped light-only, this one nearly shipped dark-only**                                                                                                           |
| ~~13~~ | ~~An override _creates_ an AA failure on the destructive button~~ — **FIXED**                                                                                                                                                                                                                                                                      | `.dark .bg-danger.text-white` repaints the label to `--c-bg-base` `#140f09` on `--c-danger` `#8a5844` = **3.23:1**. Real `text-white` would be **5.90:1**                                                                                                                                                                                                                                            | Closed by dropping `bg-danger` from that grouped selector, so the label stays real white at **5.90:1**. The rule genuinely repairs the other five fills (`bg-accent` 3.25 → 5.86, `bg-warn` 1.65 → 11.53) and they keep it; `bg-danger` is the one fill in the set that needs a LIGHT label, because its dark value is deliberately quiet                                                                                                                                                                                                                                                |
| 14     | `--c-expense-text` exists but its **value** is provisional                                                                                                                                                                                                                                                                                         | `--c-expense` `#ac7d72` as type measures **2.93:1** on its own soft ground, 3.51:1 on the card, 3.02–3.23:1 elsewhere. **142 text sites** — this is the colour of every negative amount in the app                                                                                                                                                                                                   | The token and its wiring ship; the value is a placeholder that clears 4.50:1 on every ground. **The incoming palette sets the real one** — recorded as a constraint in [palette-brief.md](palette-brief.md) §5                                                                                                                                                                                                                                                                                                                                                                           |
| 15     | `--c-transfer-text` exists but its **value** is provisional                                                                                                                                                                                                                                                                                        | `--c-transfer` as type: light 3.11–3.61:1, dark 3.13–4.00:1. Only 4 text sites, so low blast radius                                                                                                                                                                                                                                                                                                  | The only semantic failing in **both** themes, so the dark side is a real constraint too, not just light. Left at the fill value in dark rather than re-stepped, because that theme is being replaced. See [palette-brief.md](palette-brief.md) §8                                                                                                                                                                                                                                                                                                                                        |
| 17     | `--c-violet-text` exists but light does not clear AA                                                                                                                                                                                                                                                                                               | 3.35–3.85:1 as type in light; dark passes at 5.04–5.36:1. One site — the wikidata source badge, `merchants-section.tsx:65`                                                                                                                                                                                                                                                                           | **Found by the new gate rule, not by a person** — it was missing from the hand-written inventory. Value left at the fill; constraint recorded in [palette-brief.md](palette-brief.md)                                                                                                                                                                                                                                                                                                                                                                                                    |
| 16     | `--c-text-muted` is below AA nearly everywhere, and it is the most-used text colour in the app                                                                                                                                                                                                                                                     | light **3.76:1** on the card, 3.28:1 on base, 3.24:1 on elevated, 3.46:1 on tint; dark 4.50:1 on the card (misses by 0.002) and 3.97:1 on elevated. **924 call sites**                                                                                                                                                                                                                               | Not gated, not previously recorded. This is the finding that makes a naive text-role contrast gate a palette project rather than a check — which is why defect 9 is being built as override-detection instead. Fixing it is a decision about how quiet "muted" is allowed to be                                                                                                                                                                                                                                                                                                          |
| 11     | ~~`warning` is not a token either~~ **NEVER TRUE — verified 2026-08-29: zero `text-warning`/`bg-warning`/`border-warning` in `frontend/src`, and at the commit that WROTE this row the only hit was inside a test asserting the class is not used. A defect register can be wrong in the direction of inventing work, and this row is the proof.** | ~~the config defines `warn`, not `warning`; used at `bank-connections.tsx:31`, `currency-exposure-card.tsx:90` and `:98`, `render-preview-pane.tsx:391`                                                                                                                                                                                                                                              | Silent inheritance again, and `border-warning/35` additionally falls back to the global `* { border-color: --c-border }`. Cosmetic, same fix as 2                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ~~18~~ | ~~The legend chip is drawn **solid** beside a **textured** wedge~~ — **FIXED**                                                                                                                                                                                                                                                                     | was: `report-tab-categories.tsx` and `report-print-document.tsx` painted the mark via `categoryFill` and the chip with `background: color`. 6 of 12 wedge renderings landed closer to another category's chip than their own; stippled `--c3` renders `#ded2be`, ΔE **1.2** from the `--c4` chip against 21.8 from its own                                                                           | Palette-independent — all three candidate ladders scored identically, so a new palette would not have fixed it. Closed by `CategorySwatch` in `components/charts/category-texture.tsx`: the chip is an SVG rect filled through **the same `categoryFill`** as the mark, so the two composite to the same mean by construction rather than by agreement — which holds even at 8px, where the hatching is too small to resolve as a pattern. Callers pass the mark's own `texture` so a **displaced** series keys to what was drawn, not to the hash. `category-texture.test.tsx` locks it |
| 10     | Dark `--c-danger-text` on `--c-bg-elevated` is 4.42:1                                                                                                                                                                                                                                                                                              | fails AA text; clears the 3:1 non-text bar                                                                                                                                                                                                                                                                                                                                                           | Latent. `row-interactive` has **zero** adopters and is purged from the shipped CSS entirely. The pairing does occur — `notification-channels.tsx:854` and `merchants-section.tsx:208` both do `hover:bg-bg-elevated … hover:text-danger` — but both wrap an icon only, so 3:1 is the applicable bar                                                                                                                                                                                                                                                                                      |

Defects 3, 4 (the AA half), 12 and 13 are closed. 14, 15, 16 and 17 were found while closing them
— the register grows when it is used, which is the point, and 17 was found by the gate rather than
by a person. 18 was found by measuring a _claim_ rather than a token — the texture channel had been
written down as relief for the tone floor, and checking that sentence against the emitted patterns
turned up a live mismatch no colour gate can see, because it lives between two call sites — and is
now closed. Defect 12 is why a one-theme fix is never finished: the income fix was reached for
dark first and the light twin was worse, exactly as the danger split once shipped light-only.
Defects 4, 8 and 9 are the same lesson from three sides: **a gate that reads tokens cannot see
what the browser renders, and only sees the tokens it was told to read.** A CSS override defeats
it silently (4), a token absent from its parse list is invisible to it (8), and no assertion at
all covers the contrast the whole text/fill split was built to deliver (9).

## The gate's own gaps — logic before coverage

### `vorm-lijn` is a real gate that does not run in the loop — run it by hand

**The rule: run `node harness/design/vorm-lijn.mjs` before any deploy that touches cards.** It
needs a review instance on :3010 (see `harness/design/README.md`), so it is not in
`release_preflight.sh`, and it will not be: measured on this box it costs ~90s to build into
`.next-shots` plus ~25s to measure, against a full preflight of about four minutes. A lighter
variant on a test render is not available either — the seat is a property of the masonry layout
with the real card heights, which is exactly what a test render does not have.

**Why the rule exists at all.** Seven cards drifted to between 27 and 54px from their own bottom
edge, against the 17px the rule allows, and every automatic gate stayed green through it — because
the one instrument that measures it was outside the loop. `check-vorm.mjs`, which IS in preflight,
checks that the shape carries its marker; it says nothing about where the shape sits.

That is a scope question rather than a blind spot, and the two are worth telling apart: nothing was
unmeasurable, the measurement simply was not being taken. The cost of taking it automatically was
judged too high for every commit and about right for every deploy. Once.

Three defects in `check-palette.mjs` itself, found by auditing it against what it claims. They
split cleanly into two kinds, and the order matters: **fix what the gate already claims to do
before widening what it covers.** While (a) and (b) are open, a green run is not trustworthy.

### Logic — the gate does not do what it says

|         | Defect                                                                                                                                                                             | Consequence                                                                                                                                                                                                           |
| ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **(a)** | The CVD distance is computed and thrown away. `:297` measures protan/deutan into `dc`; `:298` floors on `d` (normal vision) alone and `dc` is only interpolated into the pass note | **12 pairs are unfailable by construction** — fine to normal vision, collapsed under CVD. Includes the _already-gated_ dark `expense ↔ danger-text` at protan 5.71, and light `expense ↔ transfer` at protan **3.16** |
| **(b)** | The income/expense assertion sits outside the theme loop. `:319` hard-codes `THEMES.find(t => t.mode === "light")`, then `:331` prints `both · …`                                  | A two-theme claim from a one-theme measurement — the exact failure this file's own header says it exists to prevent. Dark is worse than advertised: deutan **2.44** against the printed 2.7                           |
| **(c)** | `--c-neutral` is parsed at `:191` into a field nothing reads                                                                                                                       | Dead code, and it blocks 8 pairs from being expressible at all                                                                                                                                                        |

Measured before deciding: **(a) produced exactly one failure and (b) none.** No cascade. The single
failure was dark `--c-expense` ↔ `--c-danger-text` at CVD 5.71 against a floor of 6 — a shortfall
of **0.29**, on the pair this document already calls the tightest in the system.

**Both (a) and (b) now ship.** The one failure is held by a `PAIR_EXCEPTIONS` entry at 5.5,
explicitly **PROVISIONAL and tied to #138** — the third accepted deviation and the only one with an
expiry (ADR-0017 decision 8 lists all three with their triggers). The alternative, re-stepping dark
`--c-danger-text` to `#d2aa9e` at L 0.771, was rejected for now: it is a visible ΔE 14.1 move in a
theme already flagged provisional, and it would pre-empt the redesign that has to make that call
anyway. It does close defect 10 for free (4.42:1 → 7.53:1), which is worth remembering when #138
starts.

(b) made one number visible that had never been measured: dark `income` ↔ `expense` is **ΔE 2.4**
under CVD, worse than the light 2.7 the gate used to print for both.

### Coverage — the gate cannot see most of the system

`readTheme()` hard-codes six semantic names at `:183`. `--c-accent`, `--c-accent-text`, `--c-info`,
`--c-neutral` and `--c-danger-fill` are never read, so **30 of the 35 sub-ΔE-10 pairs are not even
expressible** as a `SEMANTIC_PAIRS` entry.

Widening it goes red immediately — dark `transfer ↔ danger` measures 5.91 and light
`income ↔ transfer` 5.25 — so this is a token re-step plus an ADR-0017 amendment, not a gate edit.
It belongs with the dark redesign (**#138**).

**The heaviest of the 35, and the one to fix first when that work starts:** light
`--c-income` ↔ `--c-accent` at ΔE **2.44**, and **0.88 under protanopia**. `lib/colors.ts` maps
`cat_income` → `income` and `cat_savings` → `accent`, so "Income" and "Savings" are adjacent
swatches in every category donut and ribbon — effectively one colour. It survived visual review
because the two are rarely prominent together, which is precisely the case a gate is for. Direct
labelling mitigates it (`kpi-hero.tsx:241`), but that relief is _recorded_ as an exception for
`--c4` and should be recorded here too rather than assumed.

#### Closed: the chart surface is no longer unchecked

The largest coverage hole was not inside `check-palette.mjs` at all — it was the hop _out_ of
the CSS. `src/lib/colors.ts` carries a second, hand-maintained copy of the palette as literal
hexes, because SVG/Recharts/canvas fills cannot follow CSS custom properties; every chart,
donut, waterfall, budget bar, heat ribbon, category dot and the PDF finisher reads from **that
file**, not from the tokens. Nothing compared the two. The backend mirror was gated and the
categorical chain was gated, so the whole structure rested on one unchecked link:

```
globals.css --(was UNCHECKED)--> lib/colors.ts --(gated)--> category_palette.py
globals.css --(gated)---------->  brand_colors.py
```

The failure mode was silent and total: a palette change updates the CSS, re-themes all the
chrome, passes every gate — and leaves every chart on the old palette, with the two halves of
one dashboard disagreeing. `frontend/scripts/check-color-mirror.mjs` closes it, in both themes,
and asserts that every `RawPalette` field is either mirrored to a token or listed as `DERIVED`
with what it derives from — so a new colour cannot silently escape the mirror. That also pins
`category_palette.py` to the CSS transitively.

It found one real divergence on its first run, recorded rather than auto-aligned: dark
`subtle` is `#9a8c72` in `colors.ts` against `--c-text-subtle` `#6e6454`. Closing it the
obvious way is a **regression**, not a fix — `C.subtle` is used as chart axis-label fill at
10–11px (`cashflow-waterfall.tsx:105,120` plus ~12 sites in `report-print-document.tsx`), and
aligning down to the token takes those labels from **5.44:1 to 3.09:1** on the dark card and
**2.73:1** on elevated, under AA for 11px type and under even the 3:1 mark bar. The token is
specified as decorative text that is never load-bearing; the charts use it as load-bearing
text. The real repair is a role decision — charts move onto a tick/text role (`axisTick`
already exists for exactly this reason), or the dark token rises. Both are palette-owner
calls, so it lapses with **#138**, which re-steps `--c-text-subtle` anyway.

## Deferred, with triggers

| Item                                                                                        | Trigger to revisit                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Dark-mode token additions                                                                   | Only if a component needs a surface level above `--c-bg-elevated` — elevated surface and border-on-dark already ship                                                                                                                                                                                                                                                                                                                                                                   |
| Her BULK-ASSIGN screen for categorising                                                     | **After launch (owner, 2026-08-02).** She draws a counterparty table — filter, search, sort, a progress bar, a suggestion per row to confirm or tick in bulk. We built a per-category cleanup workbench: pick one category, tick "only likely mistakes", review what is flagged. Same intent, different tool: hers clears a backlog, ours finds mistakes in what is already done. That is a PRODUCT choice, not a design question, and the working alternative stays until it is taken |
| ~~Replacing Hanken with a face that has real `tnum`~~                                       | **Done — ADR-0018 (2026-08-02).** The body face is Instrument Sans; `tabular-nums` is load-bearing, `check-amount-tabular.mjs` accounts for every money call site and holds the chart-axis rule to account                                                                                                                                                                                                                                                                             |
| `--c-text-subtle` at 2.04:1 on card                                                         | Before any use as body text. Legitimate as a mark/divider colour, never as prose                                                                                                                                                                                                                                                                                                                                                                                                       |
| Report **body** font (`Inter` / `SF Pro` stack in `.report-builder-preview`)                | Same pass as any further report-font work; needs the same inlined `@font-face` as the cover                                                                                                                                                                                                                                                                                                                                                                                            |
| reportlab exporter's DejaVu fonts                                                           | Retired with #734 (12 September 2026): the exporter is gone, so there is nothing left to defer                                                                                                                                                                                                                                                                                                                                                                                         |
| Categorical chroma at the dataviz floor (0.100)                                             | Only if the palette is ever judged to under-read in practice; the recorded exception explains why mean chroma 0.039 was chosen (`CHROMA_REASON`, bound `maxShortfall: 0.08`)                                                                                                                                                                                                                                                                                                           |
| Lightness band deviation (`BAND_REASON`)                                                    | **Watch:** light has consumed 0.098 of its 0.1 bound and dark 0.185 of 0.2, and dark deviates on three slots including the mid ochre `--c3` — which the "deep step / pale step" rationale does not actually cover. A further step outward fails the gate rather than warning — re-cut the ladder, do not raise the bound                                                                                                                                                               |
| Dark categorical ladder (`--c1..--c4`, flagged PROVISIONAL)                                 | Issue **#138** — `priority:low`, `status:needs-decision`, **not** scheduled work. `--c1` H150 / `--c2` H145 are the only non-warm tokens in Cognac Noir; the gate protects correctness meanwhile                                                                                                                                                                                                                                                                                       |
| ~~`--c4` at 1.53:1 vs surface (light) and `--c1` at 2.03:1 (dark)~~ — **CLOSED 2026-07-27** | Both were carried as unbounded "direct-labelling exceptions" that nothing enforced. Resolved as a **scope definition** rather than an exception: a categorical slot is held to the label, not to the 3:1 fill bar, and `check-category-labelling.mjs` now asserts the label. Two exceptions → zero. See _Scope_ above. Measuring against every ground rather than the card also showed `--c3` is 2.50–2.91 off-card, so the pair was never the whole story                             |
| The defects in "Known defects, not yet fixed"                                               | Each row states its own decision. **Only 3 and 4 are WCAG failures** — 3 is fixed, 4 belongs with the dark redesign. ΔE separation (8) is not a WCAG threshold at all                                                                                                                                                                                                                                                                                                                  |
| `text-danger` on `--c-bg-elevated` (dark, 4.42:1)                                           | Before any component puts danger text on a hovered or raised row                                                                                                                                                                                                                                                                                                                                                                                                                       |
