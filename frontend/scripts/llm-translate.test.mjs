/**
 * A batch reply from the translation model counts only when every string it was sent came back
 * under its own number (#1928). A reply that dropped one shifted every later translation onto the
 * next key, and the last key fell back to English without a word.
 */
import { describe, expect, it } from "vitest";

import { envValuesFromText, sameNumericKeys } from "./lib/llm-translate.mjs";

describe("sameNumericKeys", () => {
  it("takes a reply that holds every number it was sent", () => {
    expect(sameNumericKeys({ 0: "een", 1: "twee", 2: "drie" }, 3)).toBe(true);
  });

  it.each([
    ["one string dropped", { 0: "een", 1: "drie" }],
    ["one string added", { 0: "een", 1: "twee", 2: "drie", 3: "vier" }],
    ["a number skipped", { 0: "een", 2: "drie", 3: "vier" }],
    ["a value that is no string", { 0: "een", 1: null, 2: "drie" }],
    ["an array", ["een", "twee", "drie"]],
    ["nothing", null],
  ])("refuses a reply with %s", (_label, reply) => {
    expect(sameNumericKeys(reply, 3)).toBe(false);
  });
});

describe("envValuesFromText", () => {
  // The shapes python-dotenv 1.2.4 reads, as the shell readers read them since #2365.
  it.each([
    ["ASSISTANT_API_KEY_ANTHROPIC=sk-test-1\n", "sk-test-1"],
    ["ASSISTANT_API_KEY_ANTHROPIC=sk-test-2 # rotated\n", "sk-test-2"],
    ["ASSISTANT_API_KEY_ANTHROPIC=sk-test-3\t# rotated\r\n", "sk-test-3"],
    ['ASSISTANT_API_KEY_ANTHROPIC="sk-test-4" # rotated\n', "sk-test-4"],
    ["ASSISTANT_API_KEY_ANTHROPIC='sk-test-5'\n", "sk-test-5"],
    ['ASSISTANT_API_KEY_ANTHROPIC="sk-test-6 # inside"\n', "sk-test-6 # inside"],
    ['ASSISTANT_API_KEY_ANTHROPIC="sk-test-10"#no-blank\n', "sk-test-10"],
    ["ASSISTANT_API_KEY_ANTHROPIC=sk-test-7#no-blank\n", "sk-test-7#no-blank"],
    ["ASSISTANT_API_KEY_ANTHROPIC=#sk-test-8\n", "#sk-test-8"],
    ["ASSISTANT_API_KEY_ANTHROPIC= #only a comment\n", ""],
    ["ASSISTANT_API_KEY_ANTHROPIC = # only a comment\n", ""],
    ["ASSISTANT_API_KEY_ANTHROPIC=sk-old\nASSISTANT_API_KEY_ANTHROPIC=sk-new\n", "sk-new"],
  ])("reads %j as %j", (text, value) => {
    expect(envValuesFromText(text).get("ASSISTANT_API_KEY_ANTHROPIC")).toBe(value);
  });

  it("does not read a commented-out line", () => {
    expect(
      envValuesFromText("# ASSISTANT_API_KEY_OPENAI=sk-test-9\n").has("ASSISTANT_API_KEY_OPENAI"),
    ).toBe(false);
  });
});
