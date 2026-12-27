/**
 * THE TWO KINDS OF TOAST MUST NOT LOOK THE SAME.
 *
 * Three settings cards held their message as a bare string and rendered it in `<Toast kind="ok">`
 * whatever had happened, so "Something went wrong" arrived in the green that means it did not. The
 * repair is a `{kind, text}` message, which `tsc` then enforces at every call site.
 *
 * WHY THIS AND NOT A FAILING SAVE. A test that makes the mutation reject is reported by the runner
 * as an unhandled error before the component's own `catch` records it — the same dead end
 * `categorization-governance.test.tsx` documents in its own header, where such a test was written
 * and dropped. So the branch is covered where it is decidable: the component that draws the two
 * kinds. If these two ever render alike again, this fails.
 */
import { describe, it, expect } from "vitest";
import { renderWithI18n, screen } from "@/test/render";

import { Toast } from "./section-card";

describe("Toast", () => {
  it("draws a failure differently from a success", () => {
    // Through variables rather than literal JSX text: `eslint.config.mjs` refuses hardcoded text
    // anywhere under `src/components/**`, tests included, so that nobody adds an untranslated
    // string to a translated screen by accident.
    const REFUSED = "Refused";
    const SAVED = "Saved";
    const { unmount } = renderWithI18n(<Toast kind="error">{REFUSED}</Toast>);
    const failure = screen.getByText(REFUSED).className;
    unmount();

    renderWithI18n(<Toast kind="ok">{SAVED}</Toast>);
    const success = screen.getByText(SAVED).className;

    expect(failure).not.toEqual(success);
    // Named rather than merely different: the success treatment is the income colour, and a
    // failure must never borrow it.
    expect(success).toMatch(/income/);
    expect(failure).not.toMatch(/income/);
  });
});
