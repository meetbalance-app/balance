/**
 * THE WORD SPACE OF ONE STATE LINE — the designer's answer of 6 October 2026 to #2128 (#2185).
 *
 * "35% schuld" on Assets and debts gets `word-spacing: 0.1em`: the font's own space is 0.20em,
 * 2.0px at the line's 11.5px, and the percentage then runs into its word. Her words: this line
 * only, without a token. The line is drawn by the band every settings topic shares, so the test
 * gives two topics the same line through the real topic page and reads the style each one gets.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

const LINE = "3 items · 35% owed";

vi.mock("./topic-content", async () => {
  const { SettingsIntroBand } = await import("./section-card");
  const { useSettingsTopicState } = await import("./settings-chrome");
  function Section() {
    useSettingsTopicState({ value: "Net 120", line: LINE });
    return <SettingsIntroBand />;
  }
  return { TOPIC_COMPONENTS: new Proxy({}, { get: () => Section }) };
});
vi.mock("@/hooks/use-api", () => ({
  useAttachmentInbox: () => ({ data: undefined }),
  useSystemConfig: () => ({ data: undefined }),
}));
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ status: { demo_instance: false } }) }));
vi.mock("@/hooks/queries/region", () => ({ useInstallationRegion: () => ({ data: undefined }) }));

import { SettingsTopicPage } from "./settings-topic-page";

describe("the state line's word space (#2185)", () => {
  it("is 0.1em on Assets and debts", async () => {
    render(<SettingsTopicPage topicId="assets" />);
    expect((await screen.findByText(LINE)).style.wordSpacing).toBe("0.1em");
  });

  it("stays the font's own on another topic", async () => {
    render(<SettingsTopicPage topicId="api-keys" />);
    expect((await screen.findByText(LINE)).style.wordSpacing).toBe("");
  });
});
