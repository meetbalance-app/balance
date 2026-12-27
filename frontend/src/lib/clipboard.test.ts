/**
 * `copyText` works where this app actually runs: a secure context uses the clipboard API, a
 * plain-http LAN origin — where `navigator.clipboard` is undefined — falls back to the textarea
 * trick, and a copy that cannot happen says so with `false` rather than pretending.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { copyText } from "./clipboard";

const original = {
  clipboard: Object.getOwnPropertyDescriptor(navigator, "clipboard"),
  secure: Object.getOwnPropertyDescriptor(window, "isSecureContext"),
  exec: Object.getOwnPropertyDescriptor(Document.prototype, "execCommand"),
};

function setSecure(value: boolean | undefined) {
  Object.defineProperty(window, "isSecureContext", { value, configurable: true });
}
function setClipboard(value: unknown) {
  Object.defineProperty(navigator, "clipboard", { value, configurable: true });
}

afterEach(() => {
  if (original.clipboard) Object.defineProperty(navigator, "clipboard", original.clipboard);
  else Reflect.deleteProperty(navigator, "clipboard");
  if (original.secure) Object.defineProperty(window, "isSecureContext", original.secure);
  else Reflect.deleteProperty(window, "isSecureContext");
  Reflect.deleteProperty(document, "execCommand");
});

describe("copyText", () => {
  it("uses the clipboard API in a secure context", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    setClipboard({ writeText });
    setSecure(true);
    expect(await copyText("https://balance.example.com/api/v1/sync/callback")).toBe(true);
    expect(writeText).toHaveBeenCalledWith("https://balance.example.com/api/v1/sync/callback");
  });

  it("falls back to the textarea trick on a plain-http origin, where there is no clipboard object", async () => {
    setClipboard(undefined);
    setSecure(false);
    const exec = vi.fn().mockReturnValue(true);
    Object.defineProperty(document, "execCommand", { value: exec, configurable: true });
    expect(await copyText("abc")).toBe(true);
    expect(exec).toHaveBeenCalledWith("copy");
    // The textarea it used is gone again.
    expect(document.querySelector("textarea")).toBeNull();
  });

  it("says false when neither way can copy", async () => {
    setClipboard(undefined);
    setSecure(false);
    Object.defineProperty(document, "execCommand", { value: undefined, configurable: true });
    expect(await copyText("abc")).toBe(false);
  });
});

/**
 * ONE DOOR TO THE CLIPBOARD (#1379). Ten copy buttons — the recovery codes at setup and in their
 * panel, the authenticator key at setup and at re-enrolment, the one-time API key, and a
 * transaction's IBAN, id, JSON and raw bank text — wrote to `navigator.clipboard` themselves, so
 * over plain http each one failed with nothing on screen. They go through `copyText` now and show
 * its `false`; this walk keeps the next one from going around it.
 */
describe("the clipboard has one door", () => {
  it("no source file but this helper writes to the clipboard", () => {
    const src = resolve(__dirname, "..");
    const helper = resolve(__dirname, "clipboard.ts");
    const writers: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) {
          walk(path);
          continue;
        }
        if (!/\.tsx?$/.test(entry.name) || /\.test\.tsx?$/.test(entry.name)) continue;
        if (path === helper) continue;
        if (
          /clipboard\s*\??\.\s*write|execCommand\(\s*["\x27]copy/.test(readFileSync(path, "utf8"))
        ) {
          writers.push(relative(src, path));
        }
      }
    };
    walk(src);
    expect(writers).toEqual([]);
  });
});
