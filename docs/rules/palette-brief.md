# Palette brief — what a new colour scheme has to satisfy

For the designer working on the new light and dark schemes. This is the full set of
constraints the palette is measured against, so a scheme can be designed *with* them rather
than corrected afterwards.

Nothing here dictates how it should look. Every constraint is either a legal/accessibility
floor, a printing requirement, or a lesson from something that already went wrong once.

**Method used for every number below:** WCAG 2.x contrast; OKLab ΔE ×100; CVD simulated with
Machado–Oliveira–Fernandes (2009) at severity 1.0. The gate is
`frontend/scripts/check-palette.mjs`, and it reads the shipped tokens directly, so it can
never validate a stale copy.

---

## 1 · Every role that needs a value, both themes

Two themes ship: **Linnen** (light) and **Cognac Noir** (dark). Every token below exists in
both. Names are the CSS custom properties in `frontend/src/app/globals.css`; the same values
are mirrored in `frontend/src/lib/colors.ts` for SVG/canvas/PDF surfaces, and a test asserts
the two agree.

### Surfaces

| Token | Role |
|---|---|
| `--c-bg-base` | the page ground |
| `--c-bg-surface` | cards — the most common ground for text |
| `--c-bg-elevated` | raised / hovered rows |
| `--c-bg-tint` | a half-step between base and surface |
| `--c-bg-segment` | segmented-control track |
| `--c-statusbar` | PWA safe-area band |

### Borders

`--c-border` · `--c-border-strong` · `--c-border-soft`

### Text

`--c-text-primary` · `--c-text-secondary` · `--c-text-muted` · `--c-text-subtle`

> `--c-text-muted` is the most-used text colour in the app (**924 call sites**) and today it
> measures **3.76:1** on a card in light — below AA. See §8.

### Brand

`--c-accent` (mark/fill/border) · `--c-accent-text` · `--c-accent-mid` · `--c-accent-light` ·
`--c-accent-soft` · `--c-brand-soft`

Note `brand` is an *alias* of `accent` in Tailwind, not a separate colour.

### Semantic

Each of these needs **both** a fill value and a text value — see §5.

| Meaning | Fill token | Text token |
|---|---|---|
| money in | `--c-income` | `--c-income-text` |
| money out | `--c-expense` | `--c-expense-text` |
| internal transfer ("Kruispost") | `--c-transfer` | `--c-transfer-text` |
| warning / over budget | `--c-warn` | `--c-warn-text` |
| error / destructive | `--c-danger`, `--c-danger-fill` | `--c-danger-text` |
| system message | `--c-info` | — (fill only today) |
| investment kind | `--c-violet`, `--c-sky` | `--c-violet-text` |

Each also has a `-soft` ground: `--c-income-soft`, `--c-expense-soft`, `--c-transfer-soft`,
`--c-warn-soft`, `--c-danger-soft`, `--c-info-soft`. These are the grounds the matching text
sits on, and they are where the tightest contrast pairs live.

### Categorical (data-viz)

`--c1` … `--c4` plus `--c-neutral`. Four slots, ordered by **lightness**, and the order *is*
the ladder — never re-sort. `--c-neutral` is reserved for the genuine "Other" aggregate and
must never be a real category.

> ### These four values are FIXED INPUT, not an open design question
>
> | Slot | Value | L | C | H | on the incoming card `#FCFAF6` | worst of the seven grounds |
> |---|---|---|---|---|---|---|
> | `--c1` | **`#2b3a31`** Ink Green | 0.332 | 0.025 | 158 | 11.50:1 | 9.83:1 |
> | `--c2` | **`#5c6b5c`** Sage Deep | 0.511 | 0.030 | 145 | 5.43:1 | 4.64:1 |
> | `--c3` | **`#a88c5c`** Muted Ochre | 0.655 | 0.073 | 80 | 3.07:1 | **2.62:1** |
> | `--c4` | **`#d8cfbc`** Pale Sand | 0.857 | 0.028 | 86 | 1.48:1 | 1.27:1 |
> | `--c-neutral` | **`#b3aa9a`** | — | — | 82 | — | the "Other" aggregate, never a category |
>
> **Both columns name their ground, and that is the point.** An earlier version of this table
> quoted 11.87 / 5.60 / 3.17 / 1.53 — correct figures, measured against `#fefefc`, the card of
> the palette that ships *today*, and then printed beside tones being pinned for the *incoming*
> theme, whose card is `#FCFAF6`. Nobody could tell, because the ground was not stated. **A
> contrast number without its ground is not a number.** State it every time.
>
> `--c3` and `--c4` do not clear the 3:1 fill bar on most grounds. That is expected and
> resolved: a categorical slot is held to the **label**, not to 3:1 — see *Scope* in
> [design-system.md](design-system.md), enforced by `check-category-labelling.mjs`. The ΔE, CVD
> and lightness floors still bind.
>
> Measured: adjacent **normal-vision ΔE 17.9 / 15.9 / 20.7** · **CVD 17.8 / 13.2 / 20.4** ·
> print 1.64 / 1.82 / 2.78 (parabola). Every floor cleared, all-warm, at mean chroma 0.039.
>
> **A new scheme conforms to this ladder; the ladder does not re-open for a new scheme.** It was
> chosen from a paint card by eye and then measured, and it survives both the CVD simulation and
> the greyscale printer — the two tests that killed its predecessor. Re-deriving it is not a
> cheap way to be thorough: two rounds *generated* to satisfy a validator were rejected as
> looking cheap, and a later round asked to "pick the best warm four" came back with salmon and
> pink. **If you believe a slot must move, say which slot and why, with the measurement — do not
> return a new ladder.**
>
> The rest of the system is genuinely open, and that is where the work is: semantic tokens,
> control tokens, states, elevation and scrims, toggles, the heat ramp, the axis-tick role,
> typography, layout.

Four is deliberate: identity beyond four comes from a **texture** channel (solid / hatch /
stipple), giving 4 × 3 = 12 stable identities without a fifth hue. If the new palette wants
more slots, that changes `MAX_SLOTS` in the gate and needs a decision — it is not a drop-in.

Beside the ladder, and not part of it: the ten category **family** tokens `--cat-*` (designer,
14 September 2026), which paint only a mark next to a category's own name and never a chart
shape. Values as delivered, in all three token blocks; see design-system.md, "Category families".

**Texture does not buy slack on the ΔE floor — it costs some.** A pattern is mostly *ground*:
hatch renders at 56.4% effective tone coverage, stipple at 36.1%, so two slots carrying the
**same** texture are pulled toward the paper and toward each other. A ladder at ΔE 15 renders as
ΔE 8.4 between two hatched neighbours and **5.0** between two stippled ones. Texture separates
*different* textures; on the same texture it tightens the tone requirement. Design the ladder as
if texture were not there.

### States

`--c-skeleton-from` / `--c-skeleton-to` · `--scrollbar-thumb` / `--scrollbar-thumb-hover` ·
`--date-input-color` · `--body-gradient-1` / `--body-gradient-2`

---

## 2 · Contrast, per role, against the ground it actually renders on

**This is where every previous attempt went wrong.** A colour measured against one surface
tells you nothing about another: `--c-accent-text` is **4.91:1** on the sand base and
**3.67:1** would have been the answer for the wrong token — a difference that decides whether
a screen passes.

So: **measure each text colour against every surface it can land on, not against one
reference.**

The grounds in practice, light:

| Ground | Value today |
|---|---|
| `--c-bg-surface` (card) | `#fefefc` |
| `--c-bg-base` (sand) | `#f1eee8` |
| `--c-bg-tint` | `#f7f4ee` |
| `--c-bg-elevated` | `#f0ede4` |
| the token's own `-soft` ground | e.g. `--c-income-soft` `#ebefea` |

A semantic text colour usually sits on its **own soft ground** — a pill — and that is almost
always the tightest of the five. Design against that one first.

### The bars

| What is rendered | Required |
|---|---|
| Normal text (< 18.66px bold, < 24px) | **4.5:1** |
| Large text (≥ 18.66px bold or ≥ 24px) | 3:1 |
| Fills, borders, icons, marks | 3:1 |
| A categorical slot against the chart surface | 3:1, **or** direct labelling as the relief channel |

Alpha matters: a `bg-income-soft/40` pill composites over whatever is behind it, and the
result is a different ground. Compute the composite, do not measure the token.

---

## 3 · Pair separations, in BOTH themes, with CVD

Two colours that mean different things must not look the same — including to a colour-blind
reader. The gate asserts these as OKLab ΔE, flooring the **worse** of normal vision and CVD:

| Pair | Floor | Why |
|---|---|---|
| `expense` ↔ `danger` | **10** | an error must not read as an ordinary outgoing amount |
| `expense` ↔ `danger-text` | 6 | error text must stay distinguishable from an expense amount |
| `income` ↔ `warn` | 6 | a warning must not read as income |
| `expense` ↔ `warn` | 6 | a warning must not read as an expense |

### The categorical ladder carries a DOUBLE floor

Adjacent slots must clear **both**, and each is checked on its own terms:

| | Floor | Measured as |
|---|---|---|
| CVD | **8** | worse of simulated protanopia / deuteranopia |
| Normal vision | **15** | unsimulated |

The normal-vision floor is the one that surprises people, so here is where it comes from and what
it costs. It is set against the palette this one replaced, whose worst adjacent pair was ΔE **4.8
to full colour vision** — distinction that had to come from hue alone, and did not.

**It is reachable inside the warm vocabulary, and the shipped ladder already does it** — Papier is
all-warm, at mean chroma 0.039, and measures **15.9**. Recorded because it has been doubted twice.

The ladder occupies exactly two of the theme's bands, and **those two are the categorical
vocabulary**:

| Band | What lives there | Categorical slots |
|---|---|---|
| **140–165** sage / ink green | `accent*`, `income*`, `--c1` H158, `--c2` H145 | `--c1`, `--c2` |
| **74–95** gold / sand / ink | `warn*`, `text-*`, borders, grounds, `--c3` H80, `--c4` H86 | `--c3`, `--c4`, `--c-neutral` |
| **30–45** clay / brick | `expense`, `expense-text`, `danger`, `danger-fill`, `danger-text` — **and nothing else** | **none, and none may be added** |

**30–45 is the outgoing-money and error family, not a colour to pick from.** Putting a categorical
slot there would collide with the tokens that carry loss and failure, and at *high* lightness that
band is salmon and rose — outside the identity in the direction a reader reads as alarm. It is
listed here so it is not mistaken for available; a previous version of this brief enumerated it as
though it were, and a round came back with pink tones.

Sizing headroom rather than shopping for hues: searched over all three bands at L 0.33–0.87 with
CVD ≥ 8 and three of four fills ≥ 3:1, the best achievable worst-neighbour pair is **17.97** at
C ≤ 0.040, **21.09** at C ≤ 0.073, **27.19** at C ≤ 0.120. There is room. Leaving the warm
vocabulary is not the way to find it, and neither is 30–45.

**What binds is the lightness budget.** Between two low-chroma warm tones ΔE is almost all ΔL, so
the worst pair is decided by how evenly the span is divided. An even four-step ladder across
L 0.33–0.87 spends 0.180 per rung — **ΔE 18.0 from lightness alone**, before hue contributes
anything. A ladder that lands under the floor has usually spent ~0.40 of the 0.54 available and
given one pair ~0.10 of it. Re-step the rungs before re-hueing a slot.

One trap inside that: **two adjacent warm hues buy almost nothing.** Clay (H 44) → gold (H 79)
contributes 5.4 of chroma-plane distance at C ≈ 0.09; sage (H 145) → ochre (H 80) contributes 6.6
at *lower* chroma. If two neighbouring rungs sit in neighbouring hue families, lightness has to do
all the work for that pair.

**Both themes are measured, always.** The danger/expense split once shipped light-only: dark
`danger` sat ΔE 5.9 from dark `expense`, so in the dark theme an error still rendered as an
ordinary expense — the exact bug the light fix had closed. Tokens that separate by *hue* in a
multi-hue light theme collapse in a single-family dark theme. **A gate that checks one theme
is not a gate.**

### Pairs that were too close, and what Papier did to them — REMEASURED 2026-09-09

The four pairs below were measured on **Linnen** and listed here as the reason a new palette was
needed. Papier is that palette, and it closed them. The numbers on the right are the shipped
tokens in `globals.css`, measured with the same OKLab/Machado maths the gate uses:

| Pair | on Linnen | on Papier today |
|---|---|---|
| light `income` ↔ `accent` — *"the worst one"* | ΔE **2.44**, **0.88** protan | ΔE **18.15**, **19.21** protan |
| dark `income` ↔ `accent` | — | ΔE **18.76**, **16.48** protan |

**This table is kept rather than deleted** because the entry that mattered is the lesson: a pair
at 0.88 under protanopia shipped for months while every gate was green, since the gate could read
six token names and this pair was not among them. What closed it was a new palette, not a new
check — so the same thing can happen again to a pair nobody thought to name.

---

## 4 · Print — greyscale separation with dot gain

Balance's reports get printed, often in black and white. The categorical slots must stay
distinguishable **after** the colour is thrown away.

- Convert each slot to relative luminance, apply a standard **18% TVI (dot gain)** curve, and
  compare adjacent pairs.
- **State the curve, not just the number — and treat the result as approximate.** "18% TVI" names
  more than one formulation. Two are in circulation here, both peaking at 0.18 gain on the 50%
  patch, both defensible, and they disagree by ~0.04 on the same palette:

  | Curve on ink coverage `a = 1 − Y` | Current palette, worst adjacent pair |
  |---|---|
  | sine — `a' = a + 0.18·sin(πa)` | **1.68:1** |
  | parabola — `a' = a + 0.18·4·a·(1−a)` | **1.64:1** |

  Neither has been checked against an actual press, so this is **model uncertainty, not a
  disagreement about arithmetic**. Consequence: the print figure carries roughly ±0.04 and should
  not be read to two decimals or used as a hair-width pass/fail. Quote which curve produced any
  number you state; a bar computed one way and a candidate the other is not a comparison. Open
  question in [design-system.md](design-system.md), *Measurement discipline* §3.
- The current palette achieves a worst adjacent pair of **1.68:1** (sine; 1.64 under the parabola).
  The palette it replaced achieved **1.00:1** — two categories printed as the identical grey. That
  gap is an order of magnitude wider than the model spread, which is why the comparison holds
  regardless of which curve settles.
- Dot gain crushes the shadow end, so a deeper `--c1` buys normal-vision ΔE and **costs** print
  separation on the first pair. The print floor and the ΔE floor pull against each other down
  there; neither is free.

This is the single strongest argument for ordering the categorical ladder by **lightness**
rather than hue: lightness is the only channel that survives both CVD simulation and a
greyscale printer.

---

## 5 · Fill versus text, per semantic colour

**Any semantic colour used as both text and fill needs its own `-text` variant, in both
themes.** This is ADR-0017 decision 9 and the gate enforces it.

The reason: a fill is held to 3:1 and type to 4.5:1, so one value is being asked to satisfy
two different bars — and the fill role always wins, because a fill that is legible enough
*looks* fine while type that misses 4.5:1 also looks fine. Nothing visual tells you.

A variant whose value **equals** the fill is a perfectly good answer, when the fill already
clears 4.5:1 as type. Dark `--c-accent-text` does exactly that. The rule forces the question
to be asked; it does not dictate the answer.

Measured inventory as it stands (light theme, worst ground each token renders on as type):

| Token | Text sites | Fill sites | Worst as text | Status |
|---|---|---|---|---|
| `accent` | 157 | 233 | 3.50:1 | split, resolved |
| `brand` | 30 | 64 | 3.33:1 | resolved via `accent` |
| `danger` | 92 | 62 | 11.33:1 | split, resolved |
| `income` | 157 | 82 | 3.76:1 | split, **value provisional** |
| `expense` | 142 | 72 | **2.93:1** | split, **value provisional** — the worst in the system, and it is the colour of every negative amount |
| `transfer` | 4 | 7 | 3.11:1 light, 3.13:1 dark | split, **value provisional** — the only one failing in *both* themes |
| `warn` | 55 | 53 | 5.90:1 | dual-use and needs **no** change — proof the rule is a question, not busywork |
| `violet` | 1 | 1 | 3.35:1 light | split, **value provisional** |

Everything marked *provisional* is a placeholder that satisfies the structure and is expected
to be replaced. The structure is the durable part.

---

## 6 · The sign rule for amounts

> A monetary amount's sign is **never** conveyed by colour alone — always a sign glyph plus
> tabular alignment.

`income` and `expense` are a red/green pair **by design**, and re-hueing them is explicitly
not the fix: they measure ΔE **2.7** under protanopia (light) and **2.4** under deuteranopia
(dark) — indistinguishable either way. The protection is the `−` glyph (U+2212) and
tabular figures, and `frontend/scripts/check-amount-sign.mjs` enforces it mechanically.

**What this means for the palette:** you do not need to make income and expense
colour-blind-separable. You *do* need to leave them recognisably different to normal vision,
and you must not remove the sign glyph's job by making colour look sufficient.

One typographic consequence to preserve: amounts need **uniform digit advances**. The current
body face has them at every weight the app loads, but ships no `tnum` OpenType feature — so
`font-variant-numeric: tabular-nums` is inert and alignment is a property of the typeface
alone. If the scheme comes with a font change, that has to be re-checked.

**Measured on the binaries** (fontTools, upstream TTFs and the Google-served subsets):

| Face | `tnum` | Default digit advances | Safe for money? |
|---|---|---|---|
| Hanken Grotesk (body until ADR-0018) | **no** | **560/1000em at every weight, spread 0.0%** | yes — by the typeface |
| Newsreader (current serif) | yes | uniform per weight (566 / 588 / 611 at w400 / 500 / 600) | yes — both ways |
| Instrument Sans (proposed body) | **yes** | **70–77% spread** (`1` = 385–391 vs `0` = 666–682) | **only with `tabular-nums` applied** |
| Lora (proposed wordmark) | yes | 70.6% spread | not applicable — the wordmark has no digits |

Two consequences worth stating plainly. First, Newsreader's advance *changes with weight*, so a
theme that sets a different serif weight per mode changes table widths between light and dark —
uniform within a theme, not across them. Second, and the reason
`frontend/scripts/check-amount-tabular.mjs` exists: under Hanken the protection was invisible
because the feature is absent, so nothing tells you which amounts have it. **The gate must land
before the face changes**, not after — adding `tabular-nums` while it is inert is free, and
retrofitting it once columns are already broken means finding the damage by eye.

---

## 7 · Known traps — things that already went wrong once

### The magenta delete button

Splitting `danger` from `expense` needed a hue that was not clay. Rather than pick one from
the palette's existing vocabulary, an "alarm" family was *declared* and then tuned freely. Its
committed values drifted to `#cf5975` — **hue 7.8 at chroma 0.151**, eight degrees below
anything else in the system and 27% above the theme's own chroma ceiling. The result was a
magenta delete button in a warm chalky earth-tone product. It did not look like a bug in a
colour; it looked like a different application.

Every per-colour check passed. None of them asked *does this belong to this product*, because
that had never been written down as a property a colour must have.

**The rule that came out of it:** a colour must sit inside a hue range the theme already
occupies, at or below its chroma ceiling. Measured for the current palette:

| Theme | Hue clusters in use (tokens with C ≥ 0.01) | Max chroma |
|---|---|---|
| Linnen (light) | 34–42 · 56–58 · 74–95 · 139–165 (plus grandfathered outliers at 181, 257, 338) | 0.073 |
| Cognac Noir (dark) | one continuous warm band 39–88 (plus two green survivors at 145–150) | 0.119 |

A new scheme sets its **own** vocabulary — these numbers describe today, not a requirement.
What *is* required is that the new scheme have one, that it be written down, and that nothing
in it sits outside without a recorded reason. A palette needs a *closure* rule, not only
per-colour thresholds: thresholds tell you whether a colour is legible, never whether it is
yours.

### Light-only and dark-only fixes

This has now happened twice, in opposite directions. The `danger` split shipped light-only. The
income fix nearly shipped dark-only. Both times a real defect was found, fixed in the theme
someone happened to be looking at, and reported as closed.

**Design and check both themes together.** Dark is not light with the lightness inverted: the
current dark theme is a single warm family, so tokens that separate by hue in light collapse
there.

### Chasing the validator

Two rounds of the current palette were *generated from* a dataviz validator — pushed toward
its 0.100 chroma floor — and both were rejected as looking cheap. The one that shipped was
chosen by eye from a paint card and measured afterwards, sits at mean chroma **0.039**, and
scored **better** on every test that matters (normal-vision ΔE 15.9 vs 15.2, CVD 13.2 vs 9.1,
print greyscale 1.68 vs ~1.20).

The lesson is the order of operations, not the number: **design first, measure second, adjust
minimally.** When lightness carries identity, low chroma costs nothing in accessibility.

**A third round has since been rejected, for the opposite reason, and it was this brief's fault.**
Asked for "the best warm four-colour palette, chosen by eye" — with a hue list that wrongly included
30–45 — it came back with salmon and rose. Nothing was wrong with the answer; the question was
wrong twice over. It re-opened a ladder that a measurement *in the same document* showed was
already clearing every floor, and it enumerated the `expense`/`danger` band as though a categorical
slot could live there. Hence the fixed table in §1: **the ladder is input, not a question.** Three
rounds have now been spent re-deriving a palette that was finished, which is the real cost of
asking an open question about a settled thing.

### The three current exceptions

Deviations are allowed, but they are listed with a trigger and kept countable — a gate is only
worth its green light if the exceptions stay few.

| # | Deviation | Lapses when |
|---|---|---|
| 1 | Categorical mean chroma 0.039 against a 0.100 floor | Settled — only if the palette under-reads in practice |
| 2 | Lightness band exceeded at both ends (light 0.43–0.77, dark 0.48–0.67) | Settled — but light has used 0.098 of its 0.1 bound and dark 0.185 of 0.2, so the next step outward *fails* rather than warns |
| 3 | Dark `expense` ↔ `danger-text` floored at 5.5 instead of 6 | **PROVISIONAL — expires with this redesign.** Delete it, do not renew |

A fourth exception without an expiry is the signal that the gate is being negotiated with
rather than met.

---

## 8 · The open items the new palette was the moment to fix — ALL SIX CLOSED

Six items were listed here as "cheaper to fix inside the redesign". Papier fixed every one of
them. Remeasured against the shipped tokens on 2026-09-09, with the same maths
`check-palette.mjs` uses:

| Item | on Linnen | on Papier today |
|---|---|---|
| `--c-text-muted` below AA | 3.76:1 card, 3.24:1 elevated (light) | **5.63:1** surface, **4.98:1** elevated (light); **5.34** / **4.89** (dark) |
| light `income` ↔ `accent` | ΔE 2.44, 0.88 protan | ΔE **18.15**, **19.21** protan |
| `--c-transfer` as text | 3.11:1 light, 3.13:1 dark | **5.68:1** light, **6.41:1** dark |
| `--c-expense` as text | 2.93:1 on its own soft | **4.51:1** light, **5.07:1** dark — and `--c-expense-text` reaches **5.02:1** |
| dark categorical `--c1`/`--c2` | hue 145–150 in an all-amber theme | the green survivors are gone; dark `--c1` is `#414c5b` |
| dark `--c-danger-text` on `--c-bg-elevated` | 4.42:1 | **7.12:1** |

**Read this as a warning about lists, not as a victory lap.** Every number in the left column was
still being quoted as a live problem on 9 September — long enough for a dispatch of ten questions
to the designer to be drafted against a palette that no longer exists. A measured list goes stale
the moment the thing it measured is replaced, and nothing here announced it. Remeasure before
citing: `node frontend/scripts/check-palette.mjs` prints every value it reads.

---

## 9 · How to check a candidate scheme

```
cd frontend
npm run design:check      # runs all four gates and reports all of them
```

Four gates, each reading something different — none can stand in for another:

| Gate | Reads | Exists because |
|---|---|---|
| `check-palette.mjs` | the tokens in `globals.css` | the ladder must stay separable in both themes |
| `check-amount-sign.mjs` | the TSX | `income`/`expense` are indistinguishable under CVD, so the sign glyph is the only channel |
| `check-css-overrides.mjs` | CSS rules that repaint a colour utility | a token-reading gate cannot see `.dark .text-income { color: … }` |
| `check-color-mirror.mjs` | `src/lib/colors.ts` against the tokens | charts, canvas and the PDF read that file, not the tokens — so a token-only change re-themes the chrome and leaves every chart on the old palette |
| `check-amount-tabular.mjs` | the TSX | money columns used to align through the TYPEFACE and now align through the CSS — see §6 and ADR-0018. Hanken had no `tnum`, so `tabular-nums` was inert; Instrument Sans has `tnum` and proportional defaults, so that same declaration is the only thing holding the columns together. The gate also fails if the chart-axis rule in globals.css is deleted, since its callback exemption delegates to it |

They **all run, and all report**, even when one fails. That is deliberate: a `&&`-chain hid
the other three for exactly as long as the palette was red — i.e. throughout a redesign, the
one time all four matter at once.

Each gate prints every measurement it makes, including the accepted deviations, so a green
run still shows its work. Wired into `scripts/release_preflight.sh`, so nothing merges
without it.

The two mirrors on the other side of the CSS are gated too, so the chain is closed end to
end: `globals.css` → `lib/colors.ts` (`check-color-mirror.mjs`) → `category_palette.py`
(`backend/tests/test_category_palette.py`), and `globals.css` → `brand_colors.py`
(`backend/tests/test_brand_colors.py`). A palette change that misses any hop fails the build
rather than shipping half-applied.

Full reasoning and the audited history: [design-system.md](design-system.md) and
[ADR-0017](../decisions.md).
