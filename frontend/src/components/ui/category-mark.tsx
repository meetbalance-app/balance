/**
 * The hairline every categorical MARK carries — R3b.
 *
 * The series is not symmetric: `--c4` measures 1.48:1 against the light card and `--c1` 2.01:1
 * against the dark one. Repairing that per token per theme keeps coming back, because it is a
 * property of a four-step ladder spanning most of the lightness range, not of any one value. So
 * the shape is bounded by its own edge instead: with `inset 0 0 0 1px var(--hair)` a dot is
 * legible in either theme whatever tone it happens to hold.
 *
 * It is an INSET shadow rather than a border so the mark keeps its size — a 1px border on an
 * 8px dot changes the dot, and these sit in rows where two pixels are visible.
 *
 * Use it for anything that identifies a category by colour alone: a legend dot, a swatch, a
 * chip. A bar in a chart carries its own axis and label and does not need it.
 */
export const CATEGORY_MARK_HAIRLINE = "inset 0 0 0 1px var(--hair)";

/*
 * There is deliberately no ring helper here. R3b's other half — a mark that must identify AND
 * carry text takes a neutral ground with the category colour as an inner ring — has no case left
 * in this app: the one element that did (the counterparty avatar) lost its category colour
 * entirely under her v4.2 ruling, because a ring claiming one identity per counterparty cannot
 * be honoured by four tones. If a case appears, the ring is `inset 0 0 0 1.5px <colour>`.
 */
