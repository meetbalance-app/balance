/**
 * A German reader is shown the German page where one exists, and the English page where it does
 * not (#496).
 *
 * THE GERMAN PAGES ARE A FIXTURE HERE. None ships yet — the seven translations arrive one
 * reviewed patch at a time — and the reading path has to hold before the first one does. The
 * fixture has the shape `gen-help.mjs` writes to `content.de.json` (`gen-help.test.mjs` pins that
 * half): one page, `getting-started`, carrying its English page's heading id.
 *
 * THE FIRST TEST RUNS FIRST ON PURPOSE. Loaded pages are cached for the life of the module, and it
 * is the one test that asserts what a reader sees before they have arrived.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HELP_UI } from "@/components/help/help-ui";
import { helpPage, loadHelpTranslation, pagesInGroup } from "@/lib/help";

vi.mock("@/lib/help/content.de.json", () => ({
  default: {
    generatedBy: "frontend/scripts/gen-help.mjs",
    locale: "de",
    pages: [
      {
        id: "getting-started",
        title: "Einrichten",
        summary: "Eine Bank verknüpfen, synchronisieren lassen, dann korrigieren.",
        keywords: "einrichten, erste schritte",
        headings: [
          { id: "1-link-your-banks", text: "1 · Banken verknüpfen", level: 2, written: true },
        ],
        blocks: [
          {
            type: "paragraph",
            lede: true,
            text: [{ t: "text", v: "Du musst nicht alles beim ersten Mal richtig machen." }],
          },
          {
            type: "heading",
            level: 2,
            id: "1-link-your-banks",
            text: [{ t: "text", v: "1 · Banken verknüpfen" }],
          },
        ],
        plain: "einrichten banken verknüpfen du musst nicht alles beim ersten mal richtig machen",
      },
    ],
  },
}));

let params = new URLSearchParams("");

// The help screen reads the deployment (#2874); these tests read the self-hosted help.
vi.mock("@/hooks/queries/system", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/system")>()),
  useSystemConfig: () => ({ data: undefined }),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/help",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => params,
}));

import { HelpScreen } from "./help-screen";

describe("the reading path, page by page", () => {
  it("is English until the German pages have arrived, and German after", async () => {
    expect(helpPage("getting-started", "de")?.title).toBe("Setting up");
    await loadHelpTranslation("de");
    const page = helpPage("getting-started", "de")!;
    const english = helpPage("getting-started")!;
    expect(page.title).toBe("Einrichten");
    expect(page.lang).toBe("de");
    // A translation is the same page: its place in the index is the English page's.
    expect([page.group, page.order]).toEqual([english.group, english.order]);
  });

  it("falls back to English per page, and in a language with no pages", async () => {
    await loadHelpTranslation("de");
    await loadHelpTranslation("fr");
    const balances = helpPage("balances", "de")!;
    expect(balances.title).toBe(helpPage("balances")!.title);
    expect(balances.lang).toBeUndefined();
    expect(helpPage("getting-started", "fr")?.title).toBe("Setting up");
    expect(helpPage("getting-started")?.title).toBe("Setting up");
  });

  it("lists a group in the reader's language, German where written", async () => {
    await loadHelpTranslation("de");
    const titles = pagesInGroup("accounts", "de").map((page) => page.title);
    expect(titles).toContain("Einrichten");
    expect(titles).not.toContain("Setting up");
    expect(titles).toContain(helpPage("balances")!.title);
  });
});

describe("the help screen, for a German reader", () => {
  beforeEach(() => {
    window.localStorage.setItem("balance.locale", "de");
  });

  it("shows the German page at the English anchors, without the English note", async () => {
    params = new URLSearchParams("p=getting-started");
    render(<HelpScreen />);
    await screen.findByRole("heading", { level: 1, name: "Einrichten" }, { timeout: 5000 });
    expect(screen.getByRole("article")).toHaveAttribute("lang", "de");
    // A link into the help names an anchor, not a language: it lands on the German page too.
    expect(document.getElementById("1-link-your-banks")).not.toBeNull();
    expect(screen.queryByText(HELP_UI.englishOnly)).toBeNull();
  });

  it("shows the English page where no German one exists, and says so", async () => {
    params = new URLSearchParams("p=balances");
    render(<HelpScreen />);
    // A sibling's German title in the sidebar is the sign the German pages have arrived.
    await screen.findByRole("button", { name: "Einrichten" }, { timeout: 5000 });
    const title = helpPage("balances")!.title;
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(title);
    expect(screen.getByRole("article")).toHaveAttribute("lang", "en");
    expect(screen.getByText(HELP_UI.englishOnly)).toBeInTheDocument();
  });

  it("finds the German page by its German words", async () => {
    params = new URLSearchParams("p=getting-started");
    render(<HelpScreen />);
    await screen.findByRole("heading", { level: 1, name: "Einrichten" }, { timeout: 5000 });
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "einrichten" } });
    expect(screen.getByRole("button", { name: /Einrichten/ })).toBeInTheDocument();
  });
});

describe("the help screen, for an English reader", () => {
  it("opens the English page with the English-only note, as it always has", () => {
    params = new URLSearchParams("p=getting-started");
    render(<HelpScreen />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Setting up");
    expect(screen.getByRole("article")).toHaveAttribute("lang", "en");
    expect(screen.getByText(HELP_UI.englishOnly)).toBeInTheDocument();
  });
});
