import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { NavigationProgress, startsPageChange } from "./navigation-progress";

/**
 * The bar shows from the click on an internal link until the new path renders (#2197), and never
 * for a click that opens no new page in this tab.
 */

let pathname = "/";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));

const HERE = { origin: "http://localhost:3000", pathname: "/" };
const PLAIN = { button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false };

function link(href: string, attrs: Record<string, string> = {}): HTMLAnchorElement {
  const a = document.createElement("a");
  a.setAttribute("href", href);
  for (const [k, v] of Object.entries(attrs)) a.setAttribute(k, v);
  return a;
}

describe("startsPageChange", () => {
  it("starts for an internal link to another path", () => {
    expect(startsPageChange(link("/budgets"), PLAIN, HERE)).toBe(true);
    expect(startsPageChange(link("budgets?month=2026-10"), PLAIN, HERE)).toBe(true);
  });

  it("does not start for the path already on screen, a hash or a query change", () => {
    expect(startsPageChange(link("/"), PLAIN, HERE)).toBe(false);
    expect(startsPageChange(link("#top"), PLAIN, HERE)).toBe(false);
    expect(startsPageChange(link("/?month=2026-09"), PLAIN, HERE)).toBe(false);
  });

  it("does not start for another origin, a new tab or a download", () => {
    expect(startsPageChange(link("https://example.com/x"), PLAIN, HERE)).toBe(false);
    expect(startsPageChange(link("/budgets", { target: "_blank" }), PLAIN, HERE)).toBe(false);
    expect(startsPageChange(link("/export.csv", { download: "" }), PLAIN, HERE)).toBe(false);
    for (const key of ["metaKey", "ctrlKey", "shiftKey", "altKey"] as const) {
      expect(startsPageChange(link("/budgets"), { ...PLAIN, [key]: true }, HERE)).toBe(false);
    }
    expect(startsPageChange(link("/budgets"), { ...PLAIN, button: 1 }, HERE)).toBe(false);
  });

  it("does not start for an anchor without an address", () => {
    expect(startsPageChange(document.createElement("a"), PLAIN, HERE)).toBe(false);
  });
});

describe("NavigationProgress", () => {
  beforeEach(() => {
    pathname = "/";
  });
  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  function clickOn(href: string, init: MouseEventInit = {}) {
    const a = link(href);
    // A Next `<Link>` cancels its own click; the bar must still see it.
    a.addEventListener("click", (e) => e.preventDefault());
    document.body.appendChild(a);
    act(() => {
      a.dispatchEvent(
        new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, ...init }),
      );
    });
  }

  const bar = () => screen.getByTestId("navigation-progress");

  it("shows on the click and is gone once the new path renders", () => {
    const { rerender } = render(<NavigationProgress />);
    expect(bar().dataset.active).toBe("false");
    clickOn("/budgets");
    expect(bar().dataset.active).toBe("true");
    pathname = "/budgets";
    rerender(<NavigationProgress />);
    expect(bar().dataset.active).toBe("false");
  });

  it("stays down for a click that opens a new tab", () => {
    render(<NavigationProgress />);
    clickOn("/budgets", { metaKey: true });
    expect(bar().dataset.active).toBe("false");
  });

  it("shows on back or forward to another path", () => {
    render(<NavigationProgress />);
    window.history.pushState({}, "", "/transactions");
    act(() => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(bar().dataset.active).toBe("true");
    window.history.pushState({}, "", "/");
  });

  it("gives up when no new path ever renders", () => {
    vi.useFakeTimers();
    render(<NavigationProgress />);
    clickOn("/budgets");
    expect(bar().dataset.active).toBe("true");
    act(() => {
      vi.advanceTimersByTime(10_000);
    });
    expect(bar().dataset.active).toBe("false");
  });
});

describe("the Envelopes route while it loads", () => {
  it("draws the screen's shape at once", async () => {
    const { default: BudgetsLoading } = await import("@/app/budgets/loading");
    render(<BudgetsLoading />);
    const page = screen.getByTestId("budgets-loading");
    expect(page.getAttribute("aria-busy")).toBe("true");
    expect(page.querySelectorAll(".skeleton").length).toBeGreaterThan(4);
  });
});
