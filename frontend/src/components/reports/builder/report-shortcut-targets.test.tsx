import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";

import { TemplateLibrary } from "./template-library";

/**
 * A SHORTCUT'S TARGET HAS TO EXIST.
 *
 * MEASURED ON :3010, 3 September 2026: `cmd-F` — her section 25, "cursor in het zoekveld van de
 * bibliotheek" — left the active element as `body`. The handler was right and had been since the
 * shortcut table was built: it calls `document.querySelector("[data-library-search]")?.focus()`.
 * The attribute was on no element in the app. `?.` is what made it silent.
 *
 * WHY THIS TEST IS ABOUT THE MARK AND NOT THE KEYSTROKE. The keystroke is covered by
 * `use-report-shortcuts.test.ts`, which asserts the handler is called. What nothing covered is the
 * other half of the pair — and a query selector that matches nothing is exactly the failure an
 * optional-chained call cannot report.
 */
beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

describe("the library's search field", () => {
  it("carries the mark cmd-F looks for", () => {
    const { container } = renderWithI18n(
      <TemplateLibrary items={[]} activeId="" onSelect={vi.fn()} onStartBlank={vi.fn()} />,
    );
    const field = container.querySelector("[data-library-search]");
    expect(field, "cmd-F focuses [data-library-search]; nothing carried it").not.toBeNull();
    expect(field?.tagName.toLowerCase(), "and it has to be focusable").toBe("input");
  });
});
