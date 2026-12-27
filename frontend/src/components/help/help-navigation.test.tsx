/**
 * EVERY WAY INTO THE HELP ARRIVES AT A PAGE (#516).
 *
 * A search result opened nothing: the click pushed `/help?p=<id>`, the address bar changed, and
 * the screen went on rendering the result list. Ten help gates were green before that change and
 * green after, and none of them could have fired — they assert that pages, error codes, citations
 * and surfaces EXIST. Not one asked whether a reader can ARRIVE.
 *
 * Measured when the regression was found: of eleven entrances, ten had no test that a click lands
 * anywhere, five had no test of any kind, and none of the seven Playwright specs opens `/help`.
 *
 * SO THE ASSERTION HERE IS ALWAYS THE SAME ONE, and it is about the destination rather than the
 * click: after following the way in, the article's own `h1` is on screen. `PageHead` deliberately
 * sets no level-1 heading, so that `h1` belongs to the article and to nothing else — which is why
 * a screen still showing the result list fails this rather than passing on a heading of its own.
 *
 * TWO KINDS OF ENTRANCE, AND THEY ARE TESTED DIFFERENTLY BECAUSE THEY ARE DIFFERENT.
 *
 *   · The ones inside the help screen are buttons calling `open()`. Those are clicked, and the
 *     router below writes the search params the NEXT render reads — a mock that records `push`
 *     and never re-renders asserts the click, which was never the broken half.
 *
 *   · The ones on other surfaces are `next/link` anchors, and jsdom has no router to follow one
 *     with. For those the test takes the URL the surface publishes and renders the destination it
 *     names. That is the half nothing measured: `day-one-links.test.tsx` and
 *     `help-for-error.test.tsx` already prove the anchor is THERE, and an href is not a journey.
 *
 * The header's Help icon is the one entrance not here — it crosses a page boundary from a surface
 * that mounts the whole app shell, and it is covered by `e2e/help.spec.ts` instead, together with
 * the `##` fragment landing, which needs layout and so cannot be seen from jsdom at all.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HELP_UI } from "@/components/help/help-ui";
import { HELP_GROUPS, helpPage, pagesInGroup } from "@/lib/help";
import { HELP_CATALOGUE } from "@/lib/help/catalogue";

/**
 * A router that actually goes somewhere: `push` parses the URL into the params and fragment the
 * next render reads. Everything in this file that clicks depends on that — see the header note.
 */
let params = new URLSearchParams("");
const push = vi.fn((url: string) => {
  const [, rest = ""] = url.split("?");
  const [search = "", fragment = ""] = rest.split("#");
  params = new URLSearchParams(search);
  window.location.hash = fragment ? `#${fragment}` : "";
});

// The help screen reads the deployment (#2874); these tests read the self-hosted help.
vi.mock("@/hooks/queries/system", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/system")>()),
  useSystemConfig: () => ({ data: undefined }),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/help",
  useRouter: () => ({ push, replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => params,
}));

vi.mock("next-themes", () => ({
  useTheme: () => ({ setTheme: vi.fn(), resolvedTheme: "light" }),
}));

vi.mock("@/hooks/use-api", () => ({
  useAccounts: () => ({ data: [] }),
  useCategories: () => ({ data: [] }),
  useCategoryName: () => (id: string) => id,
  useTriggerSync: () => ({ mutate: vi.fn() }),
  useSavingsGoals: () => ({ data: [] }),
  useManualAssets: () => ({ data: [] }),
  usePaletteTransactions: () => ({ data: undefined }),
}));

import { CommandPalette } from "@/components/command-palette/command-palette";
import { HelpForError } from "@/components/help/help-for-error";
import { HelpLink } from "@/components/help/help-link";
import { HelpScreen } from "./help-screen";
import { ApiError } from "@/lib/api";

/** Open the help at a URL and answer the only question that matters: what page am I looking at? */
function arriveAt(url: string): string {
  push(url);
  push.mockClear();
  render(<HelpScreen />);
  return screen.getByRole("heading", { level: 1 }).textContent ?? "";
}

/** Start on the help screen at `url`, click something, and report where that click landed. */
function clickAndLand(url: string, click: () => void): string {
  push(url);
  push.mockClear();
  const view = render(<HelpScreen />);
  click();
  expect(push, "the entrance must ask for a page").toHaveBeenCalledTimes(1);
  expect(push.mock.calls[0]![0], "and it must be a page, not the index").toMatch(
    /^\/help\?p=[a-z0-9-]+/,
  );
  view.rerender(<HelpScreen />);
  return screen.getByRole("heading", { level: 1 }).textContent ?? "";
}

/** The page a `/help?p=…` URL names, read the way the screen reads it. */
function titleOf(url: string): string {
  const id = new URLSearchParams(url.split("?")[1]?.split("#")[0] ?? "").get("p");
  return helpPage(id)?.title ?? "";
}

beforeEach(() => {
  params = new URLSearchParams("");
  window.location.hash = "";
  push.mockClear();
});

describe("the entrances inside the help screen", () => {
  it("a search result opens the page it names", () => {
    const landed = clickAndLand("/help", () => {
      fireEvent.change(screen.getByRole("searchbox"), { target: { value: "credit card" } });
      fireEvent.click(screen.getByRole("button", { name: /credit cards/i }));
    });
    expect(landed).toContain("Credit cards");
  });

  it("a start-page question opens its answer", () => {
    const question = HELP_UI.questions[0]!;
    const landed = clickAndLand("/help", () => {
      fireEvent.click(screen.getByRole("button", { name: new RegExp(question.q, "i") }));
    });
    expect(landed).toContain(helpPage(question.page)!.title);
  });

  it("a group tile opens the first page of that group", () => {
    // The tile hands `pagesInGroup(id)[0]` to `open()`, and this reads the same function to know
    // which title to expect. That much is shared on purpose: the assertion that carries weight is
    // that an ARTICLE is on screen at all, which is what a screen still drawing the index fails.
    const group = HELP_GROUPS[0]!;
    const landed = clickAndLand("/help", () => {
      fireEvent.click(screen.getByRole("button", { name: new RegExp(group.label, "i") }));
    });
    expect(landed).toContain(pagesInGroup(group.id)[0]!.title);
  });

  it("a route step opens the article it points at", () => {
    const step = HELP_UI.route[0]!;
    const landed = clickAndLand("/help", () => {
      fireEvent.click(screen.getByRole("button", { name: new RegExp(step.step, "i") }));
    });
    expect(landed).toContain(helpPage(step.page)!.title);
  });

  it("a sidebar sibling opens the other page in this group", () => {
    const here = helpPage("balances")!;
    const sibling = pagesInGroup(here.group).find((page) => page.id !== here.id)!;
    const landed = clickAndLand(`/help?p=${here.id}`, () => {
      const nav = screen.getByRole("navigation", { name: new RegExp(here.group, "i") });
      fireEvent.click(
        Array.from(nav.querySelectorAll("button")).find(
          (button) => button.textContent?.trim() === sibling.title,
        )!,
      );
    });
    expect(landed).toContain(sibling.title);
  });

  it("Read next opens the next article", () => {
    const here = helpPage("balances")!;
    const landed = clickAndLand(`/help?p=${here.id}`, () => {
      const section = screen.getByRole("heading", { name: HELP_UI.readNext }).parentElement!;
      fireEvent.click(section.querySelectorAll("button")[0]!);
    });
    // Whichever of the two it offers, it must be a sibling and it must not be this page again.
    expect(landed).not.toContain(here.title);
    expect(pagesInGroup(here.group).map((page) => page.title)).toContain(landed);
  });

  it("the way back leaves the article for the index", () => {
    params = new URLSearchParams("p=balances");
    render(<HelpScreen />);
    const back = screen.getAllByRole("link", { name: new RegExp(HELP_UI.allTopics, "i") })[0]!;
    expect(back).toHaveAttribute("href", "/help");

    // Following it: the start page is where the index lives, and it has no article heading at all.
    params = new URLSearchParams("");
    const view = render(<HelpScreen />);
    expect(
      view.container.querySelector("h1"),
      "the index is not an article — nothing here claims to be one",
    ).toBeNull();
    expect(screen.getAllByRole("heading", { name: HELP_UI.askHeading }).length).toBeGreaterThan(0);
  });
});

describe("the entrances on other surfaces", () => {
  it("the command palette opens the page it matched", async () => {
    render(<CommandPalette />);
    fireEvent(window, new CustomEvent("kb:openPalette"));
    fireEvent.change(screen.getByRole("combobox", { hidden: true }), {
      target: { value: "credit" },
    });
    await waitFor(() => expect(screen.getByText("Credit cards")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Credit cards"));

    const url = push.mock.calls[0]![0];
    expect(url).toBe("/help?p=credit-cards");
    expect(arriveAt(url)).toContain(titleOf(url));
  });

  // Every screen that offers a way into one page. `day-one-links.test.tsx` owns the question of
  // WHICH screens carry a link; this asks the half that had no test at all — that the page each
  // link names renders when a reader follows it.
  it.each([
    "banks-and-consent",
    "errors",
    "brokers-and-investments",
    "budgets-and-envelopes",
    "security",
    "getting-started",
    "what-balance-does",
    "importing",
  ])("a screen's deep link opens %s", (page) => {
    const view = render(<HelpLink page={page} />);
    const href = view.container.querySelector("a")!.getAttribute("href")!;
    expect(href).toBe(`/help?p=${page}`);
    expect(arriveAt(href)).toContain(helpPage(page)!.title);
  });

  it("an error's What this means opens the section for that code", () => {
    const view = render(
      <HelpForError error={new ApiError(400, "no", "sync.redirect_url_outdated")} />,
    );
    const href = view.container.querySelector("a")!.getAttribute("href")!;
    expect(href).toBe("/help?p=errors#sync-redirect-url-outdated");

    expect(arriveAt(href)).toContain(titleOf(href));
    // AND THE SECTION IS REALLY THERE. This link is the only one in the app that aims at a
    // paragraph rather than a page, and it landed every reader at the top of `errors` for as long
    // as it shipped. An anchor whose target is not in the document is that bug with the href
    // still correct.
    expect(
      document.getElementById("sync-redirect-url-outdated"),
      "the fragment names a section the page does not have",
    ).not.toBeNull();
  });
});

describe("the destination itself", () => {
  // The invariant under all of the above: a page in the catalogue is a page a reader can open.
  // 26 of 27 were linked from no screen once (#489); this is the other side of that — reachable
  // by URL, which every entrance above reduces to.
  it.each(HELP_CATALOGUE.map((page) => page.id))("/help?p=%s renders that article", (id) => {
    expect(arriveAt(`/help?p=${id}`)).toContain(helpPage(id)!.title);
  });
});
