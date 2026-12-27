/**
 * The two crash screens say what happened in words, never in the error's own text (#1786).
 *
 * Both put `error.message` under an "Error details" heading, so a crash in one card showed the
 * reader "Cannot read properties of undefined (reading 'length')". The technical text goes to the
 * console through `reportFrontendError`, where whoever is helping reads it.
 */
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { renderWithI18n, screen } from "@/test/render";

import ErrorScreen from "./error";
import GlobalError from "./global-error";

const RAW = "Cannot read properties of undefined (reading 'length')";

afterEach(() => vi.restoreAllMocks());

describe("the crash screens", () => {
  it("error.tsx shows the translated sentence and sends the error's text to the console", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    renderWithI18n(<ErrorScreen error={new TypeError(RAW)} reset={() => {}} />);

    expect(screen.getByText(en.common.loadError)).toBeInTheDocument();
    expect(screen.getByText(en.common.loadErrorBody)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(RAW);
    expect(consoleError).toHaveBeenCalledWith(
      "[balance][frontend-error]",
      expect.objectContaining({ message: RAW }),
    );
  });

  it("global-error.tsx, outside the i18n provider, says it in English and never quotes the error", () => {
    const html = renderToStaticMarkup(<GlobalError error={new TypeError(RAW)} reset={() => {}} />);
    // Read as text: the markup escapes the quotes the message carries.
    const shown = new DOMParser().parseFromString(html, "text/html").body.textContent;

    expect(shown).toContain("The app hit an unexpected error");
    expect(shown).not.toContain(RAW);
  });
});
