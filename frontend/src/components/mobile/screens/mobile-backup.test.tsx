/**
 * A backup that worked says so (#462).
 *
 * The phone tapped Download backup, fetched the whole encrypted database, and dropped it: no file,
 * no message, no error. The saving was repaired first; the reporting was not. On a backup, silence
 * is indistinguishable from success and far more expensive — you find out it never worked on the
 * day you need it.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const phone = readFileSync(
  join(process.cwd(), "src/components/mobile/screens/mobile-settings.tsx"),
  "utf8",
)
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/\/\/[^\n]*/g, "");

const en = JSON.parse(readFileSync(join(process.cwd(), "src/lib/i18n/messages/en.json"), "utf8"));

describe("the phone's Download backup", () => {
  it("hands what it fetched to the shared saver", () => {
    expect(phone).toMatch(/saveBlobAsFile\(/);
  });

  it("reports success, not only failure", () => {
    expect(phone).toMatch(/backupSaved/);
    expect(en.mobile.backupSaved).toBeTruthy();
  });

  it("still reports failure", () => {
    expect(phone).toMatch(/backupFailed/);
  });
});
