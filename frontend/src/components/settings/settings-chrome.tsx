"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

/**
 * WHERE THIS TOPIC STANDS, beside the sentence that explains it — her panels 28c and 30.
 *
 * STRINGS, NOT NODES, AND THAT IS THE WHOLE POINT. This travels up from the section through
 * state, which is exactly the path that froze the router when what travelled was JSX (see the
 * note on the action slot below). A string compares by value, so a section can build this inline
 * on every render and the setter below can tell that nothing changed.
 *
 * Her drawing bolds the figure inside `line` ("**129** banken beschikbaar"). That is not built:
 * making it possible means either a node — the bug — or splitting one sentence into a number and
 * a remainder, which fixes the word order in a way Dutch allows and Finnish does not. Asked.
 */
export type SettingsTopicState = {
  /** A short state, drawn as an uppercase pill. Either this or `value`, never both. */
  badge?: string;
  /** A figure, drawn at 19px serif — the small sister of the uitwerking's 30px answer. */
  value?: string;
  /** The one measured line under it. Always present; it is what the badge cannot say. */
  line: string;
  tone?: "ok" | "error";
};

function sameTopicState(a: SettingsTopicState | null, b: SettingsTopicState | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return a.badge === b.badge && a.value === b.value && a.line === b.line && a.tone === b.tone;
}

/**
 * WHO DRAWS THE HEADING when a settings section is on its own route.
 *
 * On the old single page each section carried its own `SectionCard` head — a 27px tile, a 17px
 * serif title and the description. On a topic route that heading is the PAGE head (34px serif,
 * with the group as its kicker), so the card's own head would say the same thing twice, smaller.
 *
 * This is a context rather than a prop because the alternative is twenty edits to twenty section
 * files for something none of them should have an opinion about: a section does not know whether
 * it is one of many on a page or the whole page. The topic route says so once, here.
 *
 * THE ACTION SLOT TRAVELS BY PORTAL, AND THAT IS A BUG FIX, NOT A STYLE CHOICE.
 *
 * It was done by lifting state: a headless card called `setAction(node)` from an effect, and the
 * topic page rendered what it got beside the title. `node` is JSX, so it is a NEW object on every
 * render — the effect re-ran, set state, re-rendered, and React never reached a stable state.
 * Nothing crashed and nothing logged: the page kept painting at 60fps and the RSC request for the
 * next topic came back 200. But a navigation is a TRANSITION, and a transition cannot commit
 * while the tree it is leaving keeps scheduling work — so clicking another topic did nothing,
 * and from then on no link anywhere in the app navigated either.
 *
 * The tell was which hop worked: Enable Banking hands up no action, so leaving it was fine; every
 * topic that DOES hand one up froze the router on arrival.
 *
 * A portal has no such loop. The host element is registered once by a ref callback, and the card
 * renders into it — one state update on mount, none per render.
 */
type SettingsChrome = {
  /** True when the section is the whole page and the page head carries its title. */
  headless: boolean;
  /** Where a headless card puts what its head's action slot held. */
  actionHost: HTMLElement | null;
  /**
   * The one sentence that says what this topic is — HER PANEL 27, and it travels the same way
   * the title does. It used to stand loose above the first card; it now rides in a tinted band
   * INSIDE that card, so the screen says it once instead of twice. Null on the three wide topics,
   * which have no card shell to put it in, and off a topic route.
   */
  intro: string | null;
  /** Registers the element the section's action portals into; whoever draws it calls this. */
  hostRef: (node: HTMLElement | null) => void;
  /**
   * WHERE THE HELP MARK LANDS, and it is deliberately NOT the action's host — her answer 124 of
   * 17 September 2026. The right-hand end of the band already carries the action and the state,
   * so the book would have been the fourth thing on one line; it goes directly behind the
   * sentence instead, 8px after it. A second host rather than a prop on the band, because the
   * band is drawn from three places and only the section knows which page its topic is about.
   */
  helpHost: HTMLElement | null;
  /** Registers that second host. `SettingsIntroBand` is its only caller. */
  helpHostRef: (node: HTMLElement | null) => void;
  /** What this topic stands at, drawn to the right of the intro. Null when it has nothing to say. */
  topicState: SettingsTopicState | null;
  /** The register's word space for that state's line, on the one topic that sets it (#2185). */
  stateWordSpacing?: string | null;
  /** How a section hands its state up. Compares by value, so an inline object is safe. */
  setTopicState: (next: SettingsTopicState | null) => void;
  /**
   * A SENTENCE THAT CHANGES WITH THE STAND — her Enable Banking panel of 20 September 2026 says
   * what has to be the same on both sides while it is being set up, and what the link IS once
   * it is. The register knows one sentence per topic; only the section knows which stand it is
   * in, so it hands the other sentence up the same way it hands up its state. Null means the
   * register's sentence.
   */
  introOverride: string | null;
  setIntroOverride: (next: string | null) => void;
};

const SettingsChromeContext = createContext<SettingsChrome | null>(null);

const NO_CHROME: SettingsChrome = {
  headless: false,
  actionHost: null,
  intro: null,
  hostRef: () => {},
  helpHost: null,
  helpHostRef: () => {},
  topicState: null,
  stateWordSpacing: null,
  setTopicState: () => {},
  introOverride: null,
  setIntroOverride: () => {},
};

export function useSettingsChrome(): SettingsChrome {
  return useContext(SettingsChromeContext) ?? NO_CHROME;
}

/**
 * THE PROVIDER IS A COMPONENT OF ITS OWN, AND THAT IS A BUG FIX.
 *
 * It used to be built inside `useMemo` with the context value as its dependency — so every time
 * the value changed, `ChromeProvider` was a NEW FUNCTION, which React reads as a new component
 * TYPE and answers by unmounting the whole subtree and mounting it again. That was survivable
 * only while the host element lived OUTSIDE the provider. The moment her panel 27 moved the
 * action host into the intro band — inside the provider — it became an infinite loop: remount →
 * new host node → ref fires → `setActionHost` → new value → new type → remount. React error #185,
 * with nothing on the page but the error card.
 *
 * A component declared at module scope has one identity for the life of the module, so the value
 * can change as often as it likes and the tree below it just re-renders.
 */
export function SettingsChromeProvider({
  value,
  children,
}: {
  value: SettingsChrome;
  children: ReactNode;
}) {
  return <SettingsChromeContext.Provider value={value}>{children}</SettingsChromeContext.Provider>;
}

/**
 * Provides the headless chrome and the host element the page head must render, so a section's
 * action can land beside the page title.
 */
export function useSettingsChromeSlot(
  intro: string | null,
  stateWordSpacing: string | null = null,
) {
  const [actionHost, setActionHost] = useState<HTMLElement | null>(null);
  // A ref callback, so this fires on mount and on unmount and never once per render.
  const hostRef = useCallback((node: HTMLElement | null) => setActionHost(node), []);
  /* THE HELP MARK HAS A HOST OF ITS OWN — her answer 124: behind the sentence, and not in the
     right-hand column beside the action and the state. Same mechanism as the action host and
     for the same reason: a NODE travelling through state is what froze the router. */
  const [helpHost, setHelpHost] = useState<HTMLElement | null>(null);
  const helpHostRef = useCallback((node: HTMLElement | null) => setHelpHost(node), []);
  const [topicState, setTopicStateRaw] = useState<SettingsTopicState | null>(null);
  /* THE GUARD IS WHAT MAKES AN INLINE OBJECT SAFE. A section builds its state from its own query
     data, so it is a fresh object on every render; setting it unconditionally would re-render the
     provider, which re-renders the section, which builds another fresh object. Comparing the four
     strings ends that at the first repeat. */
  const setTopicState = useCallback((next: SettingsTopicState | null) => {
    setTopicStateRaw((prev) => (sameTopicState(prev, next) ? prev : next));
  }, []);
  // A string, so the identity guard is `===` and an unchanged sentence never re-renders the tree.
  const [introOverride, setIntroOverride] = useState<string | null>(null);
  const value = useMemo<SettingsChrome>(
    () => ({
      headless: true,
      actionHost,
      intro: introOverride ?? intro,
      hostRef,
      helpHost,
      helpHostRef,
      topicState,
      stateWordSpacing,
      setTopicState,
      introOverride,
      setIntroOverride,
    }),
    [
      actionHost,
      intro,
      introOverride,
      hostRef,
      helpHost,
      helpHostRef,
      topicState,
      stateWordSpacing,
      setTopicState,
    ],
  );
  return { hostRef, chrome: value };
}

/**
 * How a section says where its topic stands. Hand `null` when there is nothing worth saying —
 * her rule: the form without a state is complete, and a state that repeats the sentence is worse
 * than none.
 */
export function useSettingsTopicState(state: SettingsTopicState | null) {
  const { setTopicState } = useSettingsChrome();
  /* KEYED ON THE VALUES, not on the object. The object is new every render by construction; its
     contents are what changed or did not. The setter guards this a second time, so the two
     together mean a section cannot loop whichever way it builds its state. */
  const key = state
    ? `${state.badge ?? ""}\u0000${state.value ?? ""}\u0000${state.line}\u0000${state.tone ?? ""}`
    : "";
  useEffect(() => {
    setTopicState(key === "" ? null : state);
    // Leaving the topic clears it, so the next one never inherits this one's figure.
    return () => setTopicState(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, setTopicState]);
}

/**
 * How a section replaces the register's sentence for as long as it is mounted. Hand `null` to
 * say the register's; the override is cleared when the section leaves, so the next topic never
 * inherits a sentence about this one.
 */
export function useSettingsTopicIntro(sentence: string | null) {
  const { setIntroOverride } = useSettingsChrome();
  useEffect(() => {
    setIntroOverride(sentence);
    return () => setIntroOverride(null);
  }, [sentence, setIntroOverride]);
}

/** Renders a headless card's action into the page head, or nothing when there is no host yet. */
export function HandUpAction({ children }: { children: ReactNode }) {
  const { actionHost } = useSettingsChrome();
  if (!actionHost || !children) return null;
  return createPortal(children, actionHost);
}

/**
 * THE SAME HOP FOR THE HELP MARK, into the host that sits behind the sentence — her answer 124.
 *
 * A section keeps rendering its own `HelpLink`, because it is the only place that knows which
 * page its topic is about, and because off a topic route — the old single page, or a section
 * rendered on its own in a test — there is no band to portal into and the mark belongs in the
 * card head. On a topic route this moves that same node to the one place she named.
 */
export function HandUpHelp({ children }: { children: ReactNode }) {
  const { helpHost } = useSettingsChrome();
  if (!helpHost || !children) return null;
  return createPortal(children, helpHost);
}
