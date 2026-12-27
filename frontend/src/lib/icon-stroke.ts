/**
 * Converting the handoff's stroke widths to the icon set the app actually ships.
 *
 * The delivered icons are drawn on **viewBox 16** and specify stroke widths of 1.3–1.5. The app
 * ships lucide, drawn on **viewBox 24**. A stroke width is in user units, so the same number
 * paints a third thinner in our set — and the difference is not theoretical:
 *
 *   at 15px, her 1.3 on a 16 grid paints 1.22px of ink
 *   at 15px, our 1.3 on a 24 grid paints 0.81px
 *
 * Both figures are measured (`harness/design/component.mjs`, the account-menu case), not derived
 * from the markup. Copying her numbers straight across is how every icon in a component ends up
 * visibly lighter than the design while the code looks like it followed the spec exactly.
 *
 * So: multiply. `stroke16(1.3)` is 1.95, which is what lucide has to be given to draw her line.
 */
const ICON_GRID_SCALE = 24 / 16;

/** Her stroke width, on her 16-unit grid → the equivalent on lucide's 24-unit grid. */
export function stroke16(value: number): number {
  return value * ICON_GRID_SCALE;
}
