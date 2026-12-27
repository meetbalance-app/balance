/**
 * The six day-one help pages that have a screen are reachable FROM THAT SCREEN (#489).
 *
 * SIX, NOT SEVEN. `what-balance-does` answers "what is this app for at all", which is not a
 * question one screen raises — it sat in the onboarding head beside `getting-started`, and since
 * the link label is a translated generic both printed "Help". It is now reached one hop further
 * on, from the first sentence of `getting-started`, and that hop is measured at the bottom of
 * this file rather than asserted in prose.
 *
 * 26 of the 27 pages were linked from no screen at all. They were reachable only through the help
 * index, the in-help search and the command palette — three entrances that all ask the reader to
 * already know an answer exists and roughly what it is called. That is not a reader who is stuck;
 * that is a reader who is browsing. This test is deliberately blind to those three: it renders the
 * screen and looks for an anchor, so an entrance that merely reaches the index cannot make it pass.
 *
 * THE PAIRS ARE LISTED HERE, not imported from the components. A test that read the mapping out of
 * the same module the components use would assert that a constant equals itself and would stay
 * green after every link was deleted from every screen.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import * as useApi from "@/hooks/use-api";
import { helpPage } from "@/lib/help";

// Every screen below pulls its data from `use-api`. What the hooks RETURN does not matter here —
// the link sits in the section head, which renders before any of it arrives — so one proxy stands
// in for all of them rather than six hand-written mock tables that would rot separately.
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    refetch: vi.fn(),
  });
  // The real module is read for its export NAMES only — vitest refuses a mock that is missing
  // one, and a hand-written list would go stale the first time a hook is added.
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

import { OnboardingCard } from "@/components/dashboard/onboarding-card";
import { ConnectBankDialog } from "@/components/connect-bank-dialog";
import { ImportTransactionsDialog } from "@/components/dashboard/import-transactions-dialog";
import { BudgetsList } from "@/components/budgets/budgets-list";
import { AppLockSection } from "@/components/settings/sections/app-lock";
import { EnableBankingSection } from "@/components/settings/sections/enable-banking";
import { SyncSettingsSection } from "@/components/settings/sections/sync-settings";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/region": NO_ANSWER, "/api/v1/sync/list-aspsps": NO_ANSWER }),
);

/** slug → the screen a reader is looking at when that page is the answer. */
const DAY_ONE: {
  slug: string;
  screen: string;
  ui: () => React.ReactElement;
  /** Only where the screen draws NOTHING until its data lands — see the sync section below. */
  before?: () => void;
}[] = [
  {
    slug: "getting-started",
    screen: "dashboard/onboarding-card.tsx",
    ui: () => (
      <OnboardingCard
        hasAccounts={false}
        hasTransactions={false}
        bankReady={false}
        monthSet={false}
        onConnectBank={() => {}}
      />
    ),
  },
  {
    slug: "banks-and-consent",
    screen: "connect-bank-dialog.tsx",
    ui: () => <ConnectBankDialog open onClose={() => {}} />,
  },
  {
    slug: "importing",
    screen: "dashboard/import-transactions-dialog.tsx",
    ui: () => <ImportTransactionsDialog open onClose={() => {}} />,
  },
  {
    // THIRD HOME IN THREE WEEKS, and each move is recorded because the invariant is what matters
    // rather than the position. It sat on the old board's Settings-style card; that card went, and
    // her §2 put it in the page head beside the month picker. On 12 September 2026 the owner
    // struck the sub-text under three page heads and the link was what the paragraph had left —
    // one word floating over the first card. It now rides the envelope board's own `<h2>`.
    slug: "budgets-and-envelopes",
    screen: "budgets/budgets-list.tsx",
    ui: () => <BudgetsList monthKey="2026-09" />,
  },
  { slug: "security", screen: "settings/sections/app-lock.tsx", ui: () => <AppLockSection /> },
  {
    // MOVED ON 18 SEPTEMBER 2026, and the move is the point. Sync & matching carried the mark
    // into "When Balance shows an error" — a topic of its own. The errors page holds
    // `{#setting-eb}`, the section written for the Enable Banking screen, so the mark belongs
    // there and the pair below is now the one `scripts/check_help_surfaces.py --list` names.
    slug: "errors",
    screen: "settings/sections/enable-banking.tsx",
    ui: () => <EnableBankingSection />,
    // `if (isLoading || !config)` — same shape as the sync section below: without the config the
    // card is a loading line with no head, so an undefined stub measures the wrong screen.
    before: () =>
      vi.mocked(useApi.useSystemConfig).mockReturnValue({
        // The section splits the stored address into its beginning and fixed tail, so the stub
        // carries one; the rest of the config is not read on the way to the help mark.
        data: { eb_app_id: null, enable_banking_redirect_url: "", enable_banking_cert_path: "" },
      } as unknown as ReturnType<typeof useApi.useSystemConfig>),
  },
  {
    slug: "banks-and-consent",
    screen: "settings/sections/sync-settings.tsx",
    ui: () => <SyncSettingsSection />,
    // `if (!config) return null` — the whole section is absent until the system config arrives,
    // so an undefined stub measures a screen that is not on the page rather than a missing link.
    before: () =>
      vi.mocked(useApi.useSystemConfig).mockReturnValue({
        data: { sync_interval_hours: 6 },
      } as unknown as ReturnType<typeof useApi.useSystemConfig>),
  },
];

describe("the day-one help pages are linked from their own screens", () => {
  it("covers exactly the six slugs that have a screen of their own", () => {
    expect([...new Set(DAY_ONE.map((p) => p.slug))].sort()).toEqual(
      [
        "banks-and-consent",
        "budgets-and-envelopes",
        "errors",
        "getting-started",
        "importing",
        "security",
      ].sort(),
    );
  });

  for (const { slug, screen, ui, before } of DAY_ONE) {
    it(`${screen} links to /help?p=${slug}`, () => {
      before?.();
      const { unmount } = renderWithI18n(ui());
      // `document`, not the render container: two of these screens are dialogs and draw into a
      // portal, so a container-scoped query finds nothing and reports it as a missing link.
      const hrefs = Array.from(document.querySelectorAll("a[href]")).map((a) =>
        a.getAttribute("href"),
      );
      // PREFIX, not equality. A mark may name the section written for that screen
      // (`/help?p=security#setting-app-lock`), and landing ON the section is the stronger
      // result — an exact match would have failed the screens that do it right.
      expect(
        hrefs.some((href) => href === `/help?p=${slug}` || href?.startsWith(`/help?p=${slug}#`)),
        `${screen} renders no anchor to the help page it is about. Found: ${JSON.stringify(hrefs)}`,
      ).toBe(true);
      unmount();
    });
  }

  /**
   * THE SEVENTH PAGE, ONE HOP FURTHER ON. Dropping a link from a screen is only safe while the
   * page stays reachable from a screen a reader is already on, so the replacement route is a
   * test and not a note: `getting-started` — the page the onboarding card does link — opens with
   * a link to the map. Delete that sentence from `docs/help/getting-started.md` and this fails.
   */
  it("getting-started carries the way on to what-balance-does", () => {
    const page = helpPage("getting-started");
    expect(page, "the page the onboarding card links to is gone").toBeTruthy();
    // A link is a `{ t: "link", href }` span that may sit in a paragraph, a list item, a table
    // cell or a callout. Searching the serialised blocks asks the one question that matters —
    // is the anchor anywhere on this page — without a walker per block type.
    expect(JSON.stringify(page!.blocks)).toContain('"href":"/help?p=what-balance-does"');
  });
});
