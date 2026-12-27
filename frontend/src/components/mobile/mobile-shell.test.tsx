/**
 * The phone shell routes by prefix, not by exact pathname (#481).
 *
 * `pathname === "/reports"` does not match `/reports/builder`, so that route fell through to
 * `children` — the full desktop report builder, rendered inside the phone chrome, on a screen its
 * multi-pane layout was never designed for. Anything that navigates there lands a reader in it:
 * a pasted link, a bookmark, the command palette's Report builder entry.
 */
import { beforeEach, describe, it, expect, vi } from "vitest";
import { renderWithI18n, screen } from "@/test/render";

const pathnameRef = { current: "/" };
const searchRef = { current: new URLSearchParams() };
const replace = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => pathnameRef.current,
  useRouter: () => ({ push: vi.fn(), replace }),
  useSearchParams: () => searchRef.current,
}));
// The shell imports through the `@/` alias, so the mocks must use the same specifier — a relative
// path intercepts nothing and every screen arrives as `undefined`.
vi.mock("@/components/mobile/mobile-header", () => ({ MobileHeader: () => <header /> }));
vi.mock("@/components/mobile/screens/mobile-dashboard", () => ({
  MobileDashboard: () => <div data-testid="dashboard" />,
}));
vi.mock("@/components/mobile/screens/mobile-transactions", () => ({
  MobileTransactions: () => <div data-testid="txns" />,
}));
vi.mock("@/components/mobile/screens/mobile-reports", () => ({
  MobileReports: () => <div data-testid="phone-reports" />,
}));
vi.mock("@/components/mobile/screens/mobile-settings", () => ({
  MobileSettings: () => <div data-testid="settings" />,
}));
vi.mock("@/components/mobile/screens/mobile-budgets", () => ({
  MobileBudgets: () => <div data-testid="phone-budgets" />,
}));
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  // The dashboard and transactions tabs carry the receipt button, which the reports tab does not.
  useUploadReceipt: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

/* jsdom has no `Element.prototype.scrollTo`. Real browsers do, and the shell uses it both for the
   status-bar tap and for returning to the top on a route change, so the polyfill belongs here
   rather than an optional call in the component. */
if (!Element.prototype.scrollTo) {
  Element.prototype.scrollTo = function scrollTo() {};
}

import { MobileAppShell } from "./mobile-shell";
import { SETTINGS_TOPIC_LIST } from "@/components/settings/registry";

function renderAt(path: string) {
  pathnameRef.current = path;
  return renderWithI18n(
    <MobileAppShell>
      <div data-testid="desktop-fallthrough" />
    </MobileAppShell>,
  );
}

/** `<main>` is the phone's only scroll container: `html` and `body` are `overflow:hidden`, so the
 *  document itself never scrolls and `window.scrollY` is always 0. */
function shellMain(): HTMLElement {
  const main = document.querySelector("main");
  expect(main).not.toBeNull();
  return main as HTMLElement;
}

describe("the phone shell and the report builder route", () => {
  it("offers no Reports tab and no Reports menu row — the owner's decision on #644", () => {
    // `/settings`: the one screen mocked here that asks nothing of the API.
    renderAt("/settings");
    const tabs = Array.from(document.querySelectorAll("nav button")).map((b) =>
      (b.textContent ?? "").trim(),
    );
    expect(tabs, "three tabs, none of them Reports").toEqual([
      "Dashboard",
      "Transactions",
      "Settings",
    ]);
  });

  /* INSIGHTS REPLACED REPORTS ON THE DESKTOP ONLY (her brief of 25 September 2026, §2), and every
     old address now redirects to it — so unnamed here, `/insights` would draw the desktop page
     inside the phone chrome, which is #481 again under a new name. */
  it("keeps /insights on the phone Reports screen, as her brief leaves the phone (§2)", () => {
    renderAt("/insights");
    expect(screen.queryByTestId("desktop-fallthrough")).toBeNull();
    expect(screen.getByTestId("phone-reports")).toBeInTheDocument();
  });

  it("does not fall through to the desktop builder on /insights/builder", () => {
    renderAt("/insights/builder");
    expect(screen.queryByTestId("desktop-fallthrough")).toBeNull();
    expect(screen.getByTestId("phone-reports")).toBeInTheDocument();
  });
});

/**
 * THE SCREEN THAT ARRIVES ALREADY SCROLLED.
 *
 * `<main>` is not remounted on a route change — the four tab screens swap inside it while its
 * `scrollTop` stays exactly where the previous screen left it — and Next's own scroll handling
 * cannot compensate, because on those routes the shell renders its own screen and never uses
 * `children`. So opening Transactions from halfway down the dashboard landed the reader halfway
 * down the list. A tester called it "het scherm springt weg".
 */
describe("the phone shell and its scroll position", () => {
  it("returns to the top when the route changes", () => {
    const { rerender } = renderAt("/insights");
    const main = shellMain();
    const scrollTo = vi.fn();
    main.scrollTo = scrollTo as unknown as HTMLElement["scrollTo"];

    pathnameRef.current = "/settings";
    rerender(
      <MobileAppShell>
        <div data-testid="desktop-fallthrough" />
      </MobileAppShell>,
    );

    expect(screen.getByTestId("settings")).toBeInTheDocument();
    expect(scrollTo).toHaveBeenCalledWith({ top: 0, behavior: "auto" });
  });

  it("does not scroll again while the route stays put", () => {
    const { rerender } = renderAt("/insights");
    const main = shellMain();
    const scrollTo = vi.fn();
    main.scrollTo = scrollTo as unknown as HTMLElement["scrollTo"];

    rerender(
      <MobileAppShell>
        <div data-testid="desktop-fallthrough" />
      </MobileAppShell>,
    );

    expect(scrollTo).not.toHaveBeenCalled();
  });
});

/**
 * `/budgets` is the same shape of route as `/reports/builder` was.
 *
 * The envelope board became its own screen, and on a phone the desktop board is not the thing to
 * draw: it is a five-across control row and a seven-column table. Unnamed here, the route falls
 * through to `children` and does exactly that — the failure #481 recorded, one route later.
 */
describe("the phone shell and the budgets route", () => {
  it("draws the phone budgets screen at /budgets", () => {
    renderAt("/budgets");
    expect(screen.getByTestId("phone-budgets")).toBeInTheDocument();
    expect(screen.queryByTestId("desktop-fallthrough")).not.toBeInTheDocument();
  });
});

/**
 * TWO ADDRESSES THE DESKTOP ANSWERS AND THE PHONE THREW AWAY (#1377).
 *
 * `/transactions?cleanup=1` is the workbench's old deep-link, and the desktop page sends it on to
 * the question screen before its table mounts — but this shell draws its own list for
 * `/transactions` and never renders that page, so a bookmark or an old notification landed on the
 * phone's list. `/settings/sessions` is the desktop header's route to the devices list, and the
 * shell matched `/settings` exactly, so it fell through to the desktop's fixed-column table.
 */
describe("the phone shell and the routes the desktop answers", () => {
  beforeEach(() => {
    searchRef.current = new URLSearchParams();
    replace.mockClear();
  });

  it("sends /transactions?cleanup=1 to the question screen without drawing the list", () => {
    searchRef.current = new URLSearchParams("cleanup=1");
    renderAt("/transactions");
    expect(replace).toHaveBeenCalledWith("/questions");
    expect(screen.queryByTestId("txns")).toBeNull();
  });

  it("leaves an ordinary visit to the list alone", () => {
    renderAt("/transactions");
    expect(replace).not.toHaveBeenCalledWith("/questions");
    expect(screen.getByTestId("txns")).toBeInTheDocument();
  });

  it("opens /settings/sessions in the phone's settings screen, not the desktop table", () => {
    renderAt("/settings/sessions");
    expect(screen.getByTestId("settings")).toBeInTheDocument();
    expect(screen.queryByTestId("desktop-fallthrough")).toBeNull();
  });
});

/**
 * EVERY SETTINGS TOPIC OPENS THE PHONE SETTINGS (#2067).
 *
 * The shell drew its own Settings only for `/settings` and `/settings/sessions`, so a typed address,
 * a bookmark, the command palette or a message link to any other topic drew the desktop section
 * inside the phone chrome: at `/settings/notifications` the full grid, the button that subscribes
 * a browser and the low-balance field. An address that names no topic, or a retired one, still
 * reaches the route, which answers with its not-found page or its redirect (#1820).
 */
describe("the phone shell and the settings topics", () => {
  it("opens /settings/notifications in the phone's settings screen, not the desktop grid", () => {
    renderAt("/settings/notifications");
    expect(screen.getByTestId("settings")).toBeInTheDocument();
    expect(screen.queryByTestId("desktop-fallthrough")).toBeNull();
  });

  it.each(SETTINGS_TOPIC_LIST.map((topic) => topic.id))(
    "opens /settings/%s in the phone's settings screen",
    (id) => {
      renderAt(`/settings/${id}`);
      expect(screen.getByTestId("settings")).toBeInTheDocument();
      expect(screen.queryByTestId("desktop-fallthrough")).toBeNull();
    },
  );

  it.each(["/settings/no-such-topic", "/settings/investments"])(
    "leaves %s to the route, which answers it",
    (path) => {
      renderAt(path);
      expect(screen.getByTestId("desktop-fallthrough")).toBeInTheDocument();
      expect(screen.queryByTestId("settings")).toBeNull();
    },
  );

  it("lights the Settings tab at /settings/notifications", () => {
    renderAt("/settings/notifications");
    expect(screen.getByRole("button", { name: "Settings" })).toHaveClass("text-accent");
  });
});
