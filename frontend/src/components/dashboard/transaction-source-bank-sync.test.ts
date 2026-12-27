/**
 * A ROW A BANK SYNC BROUGHT IS NOT CALLED "PSD2" (#1932).
 *
 * The source a transaction came from is worked out from its id (`import_source` in the backend's
 * transaction schema): every id without an import, a manual or a legacy prefix is "psd2" — and a
 * SimpleFIN Bridge row (`sfin_…`) is one of them. Its label read "PSD2 sync", a European rule's
 * name on a row from an American bank, in the transaction's detail and in the list's source
 * filter, which finds both. The label is the neutral "Bank sync" now, read from one key.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";
import { importSourceMeta } from "./transaction-cells";

type Messages = Record<string, unknown>;

function label(messages: Messages, key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Messages | undefined)?.[part], messages);
  if (typeof value !== "string") throw new Error(`no message at ${key}`);
  return value;
}

const SRC = join(process.cwd(), "src");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.tsx?$/.test(name) && !name.includes(".test.") ? [path] : [];
  });
}

describe("the source label of a synced row", () => {
  it.each([
    ["en", en, "Bank sync"],
    ["nl", nl, "Banksync"],
  ] as const)("reads %s: %s", (_locale, messages, expected) => {
    const meta = importSourceMeta("psd2");
    expect(meta).toBeDefined();
    const text = label(messages as Messages, meta!.labelKey);
    expect(text).toBe(expected);
    expect(text).not.toMatch(/PSD2/);
  });

  it("is read from that one key, in the detail and in the source filter", () => {
    const naming = sources(SRC)
      .filter((file) => readFileSync(file, "utf8").includes("transactions.sourcePsd2"))
      .map((file) => relative(SRC, file));
    expect(naming).toEqual([]);
  });
});
