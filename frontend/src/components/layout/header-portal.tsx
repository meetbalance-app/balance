/**
 * THIS FILE USED TO BE A PORTAL AND IS NOW ONE MEASURE, and the history is the point.
 *
 * `HeaderPortal` existed so a page could draw a control up in the shell's chrome row: the control
 * belonged to the page — its state, its handlers, its props — while its PLACE belonged to the
 * header, which the app shell renders a level above and which outlives every page. A portal was
 * the honest way to say that, rather than lifting dashboard state into a component /settings and
 * /reports also mount.
 *
 * IT HAD FOUR SLOTS, THEN ONE, THEN NONE, and each retirement had its own reason.
 *   `title` and `alert` went when her deel 1 moved the page head INTO the page: the period is the
 *     page title and the sentence about it is the page's own, so both became props.
 *   `state` went on 9 September, the other way round — her complete header makes the Zen control
 *     part of the chrome rather than of the board, so the shell draws it and needs nothing sent up.
 *   `tool` went on 11 September, the owner's ruling, and it is the one that took the mechanism
 *     with it. That slot carried the dashboard's cards button, which meant the chrome row held six
 *     glyphs on the board and five everywhere else: leave the board and the links close up, so the
 *     whole right-hand side of the header shifted on every navigation. Her own sentence about that
 *     band — *"de kopbalk zelf is nu op elk scherm gelijk"* — was true of everything in it except
 *     that one control. It now stands in the dashboard's own page head beside the Zen switch:
 *     visible on the only screen it acts on, absent from the chrome every screen shares.
 *
 * The membership rule it was built on still holds and is worth keeping written down: a control
 * belongs in the shell's row when the CONTROL is the page's and the PLACE is the shell's. All four
 * slots eventually failed that test — three because the place moved, and the last because the
 * price of the place was a header that would not stand still.
 *
 * What is left is the measure below, which four surfaces read from here. The file keeps its name
 * because that is where they import it from.
 */

/**
 * HOW FAR A FLOATING PANEL IN THE HEADER HANGS BELOW ITS BUTTON — 10px, her ruling of 8 August
 * 2026, and the number comes off her ijkpunt rather than out of taste: the period drawer and the
 * notifications drawer both hang at `top: calc(100% + 10px)` there, and they are the only two
 * surfaces in her drawing that do this.
 *
 * It lives here as ONE constant because the drift is the finding. She said we had three values for
 * this distance; there were four — the period picker at 8, the notifications panel at 9, the
 * account and hamburger menus at 6, and the language menu at 4. Four spellings of "just under the
 * button", none of them wrong on its own, and no two the same. That is the same shape as the drift
 * R32 closed on the drawer measures.
 *
 * The rule it carries: a floating panel in the header hangs UNDER its button, 10px clear, right
 * edges flush — and it never covers its own trigger, because a menu that hides the button you
 * pressed has taken away the thing you need to close it.
 */
export const HEADER_PANEL_DROP = 10;
