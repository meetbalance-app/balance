/**
 * SimpleFIN Bridge is offered where the installation's country routes its bank link to it (#1795,
 * #1799): the United States and Canada, not Europe, the United Kingdom or an import-only country.
 */
import { describe, expect, it } from "vitest";

import { SETTINGS_TOPIC_LIST, isTopicOffered } from "@/components/settings/registry";

import { simplefinOffered } from "./simplefin-offered";

describe("where SimpleFIN is offered", () => {
  it("follows the bank route the country sets", () => {
    expect(simplefinOffered("simplefin")).toBe(true);
    expect(simplefinOffered("enable_banking")).toBe(false);
    expect(simplefinOffered("import")).toBe(false);
  });

  it("shows the SimpleFIN topic only on that route, and every other topic everywhere", () => {
    const simplefin = SETTINGS_TOPIC_LIST.find((topic) => topic.id === "simplefin");
    expect(simplefin).toBeDefined();
    expect(isTopicOffered(simplefin!, "simplefin")).toBe(true);
    expect(isTopicOffered(simplefin!, "enable_banking")).toBe(false);
    const others = SETTINGS_TOPIC_LIST.filter((topic) => topic.id !== "simplefin");
    expect(others.every((topic) => isTopicOffered(topic, "import"))).toBe(true);
  });
});
