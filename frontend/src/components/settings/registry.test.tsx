/**
 * THE REGISTER IS THE ONLY LIST, AND THESE ARE THE WAYS IT CAN STOP BEING ONE.
 *
 * Three drifts existed on the single settings page and all three came from keeping the menu and
 * the content in two places: `trusted-proxies` was rendered with no menu entry, the initial
 * active id was `"eb"` (nothing answers to that; it is `enable-banking`), and `#investments` was
 * a deep link with no entry of its own. The id -> component map in `topic-content.tsx` closes
 * the first of those in `tsc` — a topic with no component is a type error — so what is left to
 * test here is everything a type cannot see: that the labels resolve, that the groups are real,
 * and that splitting the three tab wrappers did not quietly unlock two topics on the demo box.
 */
import { describe, it, expect } from "vitest";
import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";
import {
  SETTINGS_GROUPS,
  SETTINGS_TOPIC_LIST,
  DEFAULT_SETTINGS_TOPIC,
  findSettingsTopic,
  isSettingsTopicId,
  placeForLegacyAnchor,
  topicForLegacyAnchor,
} from "./registry";
import { TOPIC_COMPONENTS } from "./topic-content";

function lookup(messages: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((node, part) => {
    if (typeof node !== "object" || node === null) return undefined;
    return (node as Record<string, unknown>)[part];
  }, messages);
}

describe("the settings register", () => {
  it("carries the twenty topics the three tab wrappers split into, the one #1087 added, the region of #1799 and SimpleFIN of #1795, less Investments (#1820)", () => {
    expect(SETTINGS_TOPIC_LIST).toHaveLength(22);
  });

  /* INVESTMENTS IS NO TOPIC OF ITS OWN (#1820) — the owner, 30 September 2026: its list moves into
     Assets & liabilities. No id, no route, no menu label; what it held is found there. */
  it("has no Investments topic", () => {
    expect(findSettingsTopic("investments")).toBeUndefined();
    expect(SETTINGS_TOPIC_LIST.map((topic) => topic.labelKey)).not.toContain(
      "settings.investments.title",
    );
  });

  it("gives every topic a component, and every component a topic", () => {
    const registered = SETTINGS_TOPIC_LIST.map((topic) => topic.id).sort();
    expect(Object.keys(TOPIC_COMPONENTS).sort()).toEqual(registered);
  });

  it("has no duplicate ids", () => {
    const ids = SETTINGS_TOPIC_LIST.map((topic) => topic.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("puts every topic in a group the sidebar renders", () => {
    const groups = new Set(SETTINGS_GROUPS.map((group) => group.id));
    for (const topic of SETTINGS_TOPIC_LIST) {
      expect(groups).toContain(topic.group);
    }
  });

  it("leaves no group empty", () => {
    for (const group of SETTINGS_GROUPS) {
      expect(SETTINGS_TOPIC_LIST.some((topic) => topic.group === group.id)).toBe(true);
    }
  });

  // A missing key renders as the key itself, which is how "settings.navGroupEngine" reaches a
  // sidebar. Both files are checked because en is the source and nl is hand-written Dutch.
  it.each([
    ["en", en],
    ["nl", nl],
  ])("resolves every label and description in %s", (_locale, messages) => {
    for (const group of SETTINGS_GROUPS) {
      expect(typeof lookup(messages, group.labelKey)).toBe("string");
    }
    for (const topic of SETTINGS_TOPIC_LIST) {
      expect(typeof lookup(messages, topic.labelKey)).toBe("string");
      expect(typeof lookup(messages, topic.descKey)).toBe("string");
    }
  });

  /**
   * The eight blocks that were wrapped in `<DemoLocked>` on the single page, by topic. Two of
   * them inherited the lock from a wrapper rather than owning it — `salary-cycle` rendered
   * inside the `sync` block and `integrations` was the second tab of `system` — so splitting
   * the wrappers is exactly where a lock goes missing without anything failing.
   */
  it("keeps the demo lock on the topics that had one, including the two that inherited it", () => {
    const locked = SETTINGS_TOPIC_LIST.filter((topic) => topic.demoLocked)
      .map((topic) => topic.id)
      .sort();
    expect(locked).toEqual(
      [
        "enable-banking",
        "sync",
        "salary-cycle",
        "trusted-proxies",
        "app-lock",
        "api-keys",
        "sessions",
        "assistant",
        "system",
        "integrations",
        "logs",
        // #1636: the topics whose routes reach outside, closed in the demo.
        "crypto",
        "notifications",
        "notification-channels",
        // #1799: the demo's country and time zone are its household's.
        "region",
        // #1795: SimpleFIN Bridge, a bank connection, which the demo does not have (#1117).
        "simplefin",
      ].sort(),
    );
  });

  /**
   * THE SEARCH HAS TO REACH INSIDE A TOPIC, not just across the twenty names — her ruling of
   * 17 September 2026. None of the words below appears in the name of the topic it belongs to,
   * so a name filter finds none of them, and each one lands on exactly one topic.
   *
   * This asserts the INDEX the sidebar builds, not the component: the index is where the
   * behaviour lives, and a namespace going missing from the register is exactly what would
   * break it silently.
   */
  describe("the search index", () => {
    function haystack(topicId: string): string {
      const topic = SETTINGS_TOPIC_LIST.find((candidate) => candidate.id === topicId);
      if (!topic) throw new Error(`no such topic: ${topicId}`);
      const words: string[] = [];
      const walk = (node: unknown) => {
        if (typeof node === "string") words.push(node);
        else if (node && typeof node === "object")
          Object.values(node as Record<string, unknown>).forEach(walk);
      };
      for (const namespace of topic.searchNamespaces) {
        walk(
          namespace
            .split(".")
            .reduce<unknown>(
              (node, part) =>
                node && typeof node === "object"
                  ? (node as Record<string, unknown>)[part]
                  : undefined,
              nl,
            ),
        );
      }
      return words.join(" ").toLocaleLowerCase();
    }

    /* Measured across all twenty namespaces: each of these belongs to exactly one topic.

       "x-forwarded" USED TO BE THE CASE HERE and is not any more. The designer shortened
       `settings.trustedProxies.description` on 17 September to fit the page head on one
       line, and the header names went with it — so the word a reader would most plausibly
       search for no longer appears anywhere in that topic. "loopback" replaces it as the
       assertion; the loss itself is reported back to her rather than papered over. */
    it.each([
      ["regex", "rules"],
      ["apprise", "notification-channels"],
      ["ollama", "assistant"],
      ["bitcoin", "crypto"],
      ["loopback", "trusted-proxies"],
      // A pension type: only a holding speaks of one, and holdings are rows on assets (#1820).
      ["lijfrente", "assets"],
    ])("finds %s under %s and nowhere else", (needle, expected) => {
      const hits = SETTINGS_TOPIC_LIST.filter((topic) => haystack(topic.id).includes(needle)).map(
        (topic) => topic.id,
      );
      expect(hits).toEqual([expected]);
    });

    /* "passkey" WAS EXCLUSIVE TO APP-LOCK until #1353: signing out everywhere now removes every
       passkey, and the sessions topic says so — which is exactly where a reader looking for what
       happened to their passkey should also land. And since #1814 the system topic: it shows the
       name passkeys work under and says when they cannot sign in from the address in use. */
    it("finds passkey under app-lock, sessions and system", () => {
      const hits = SETTINGS_TOPIC_LIST.filter((topic) =>
        haystack(topic.id).includes("passkey"),
      ).map((topic) => topic.id);
      expect(hits).toEqual(["app-lock", "sessions", "system"]);
    });

    // Her own example, and it is NOT exclusive — "IBAN" is a word three topics use. That is the
    // right answer rather than a defect: a reader typing it may want the rule that matches on a
    // counterparty IBAN, the merchant alias keyed by one, or the engine stage that reads one.
    // What matters is that a name filter finds none of them.
    it("finds IBAN in every topic that speaks of one, and in no topic's name", () => {
      const byIndex = SETTINGS_TOPIC_LIST.filter((topic) =>
        haystack(topic.id).includes("iban"),
      ).map((topic) => topic.id);
      expect(byIndex).toContain("rules");
      expect(byIndex.length).toBeGreaterThan(1);

      const byName = SETTINGS_TOPIC_LIST.filter((topic) =>
        topic.id.toLocaleLowerCase().includes("iban"),
      );
      expect(byName).toHaveLength(0);
    });

    it("gives every topic something to be found by", () => {
      for (const topic of SETTINGS_TOPIC_LIST) {
        expect(topic.searchNamespaces.length).toBeGreaterThan(0);
        expect(haystack(topic.id).length).toBeGreaterThan(0);
      }
    });
  });

  it("folds the sidebar away for no topic — one width for all twenty", () => {
    /* CATEGORIES, RECEIPTS AND RULES LEFT THIS LIST on 18–19 September 2026 — her three drawings
       (heads as rows and the rest as chips; one line per receipt with one open; bands and a
       closed form) and the owner's ruling that Rules is a normal topic too. */
    const wide = SETTINGS_TOPIC_LIST.filter((topic) => topic.width === "wide").map((t) => t.id);
    expect(wide).toEqual([]);
  });

  it("opens on a topic that exists", () => {
    expect(isSettingsTopicId(DEFAULT_SETTINGS_TOPIC)).toBe(true);
    expect(findSettingsTopic(DEFAULT_SETTINGS_TOPIC)).toBeDefined();
  });

  it("refuses an id nothing answers to", () => {
    expect(isSettingsTopicId("eb")).toBe(false);
    expect(findSettingsTopic("eb")).toBeUndefined();
  });

  describe("the old anchors", () => {
    // `/settings#<id>` is linked from the header, the ML review badge, the assistant panel and
    // the KPI hero. A fragment never reaches the server, so these resolve on the client.
    it.each([
      ["enable-banking", "enable-banking"],
      ["system", "system"],
      ["categorization", "categorization"],
      ["assistant", "assistant"],
      ["assets", "assets"],
      ["crypto", "crypto"],
      ["trusted-proxies", "trusted-proxies"],
    ])("keeps %s pointing at its own topic", (anchor, expected) => {
      expect(topicForLegacyAnchor(anchor)).toBe(expected);
    });

    it("sends the retired ids somewhere real", () => {
      // `eb` was the initial active id and addressed nothing; `apikeys` gained its hyphen.
      expect(topicForLegacyAnchor("eb")).toBe("enable-banking");
      expect(topicForLegacyAnchor("apikeys")).toBe("api-keys");
      // Neither names a place inside its topic: they land at the top.
      expect(placeForLegacyAnchor("eb")).toBeUndefined();
      expect(placeForLegacyAnchor("assets")).toBeUndefined();
    });

    /* `#investments` WAS A TOPIC and `#holdings` the tab wrapper that opened on it. Since #1820 the
       holdings are rows of the one list on Assets & liabilities, which carries that id, so both
       land on that topic AT that list — the place is the half of the address a topic id cannot
       carry. */
    it.each(["investments", "holdings"])("sends #%s to the one list on assets", (anchor) => {
      expect(topicForLegacyAnchor(anchor)).toBe("assets");
      expect(placeForLegacyAnchor(anchor)).toBe("investments");
    });

    it("sends the two anchors the 19 September measurement found stranded somewhere chosen", () => {
      // `#accounts` was linked from three "connect an account" buttons and landed on the default
      // topic by fallback; `#rules-section` was the way from a transaction to "make a rule" and
      // landed there too, with its query dropped. The call sites name their topic now; these are
      // the net under any old link (a bookmark, a notification written before the change).
      expect(topicForLegacyAnchor("accounts")).toBe("enable-banking");
      expect(topicForLegacyAnchor("rules-section")).toBe("rules");
    });

    it("does not invent a destination for an anchor that has none", () => {
      expect(topicForLegacyAnchor("nothing-of-the-sort")).toBeUndefined();
    });
  });
});
