/**
 * THE PHONE'S SETTINGS HAVE THE PAGES ITS OWN SENTENCES SEND YOU TO (#1932).
 *
 * On a US or Canadian installation the phone's Bank connections view says to set the bank link up
 * "under Settings, SimpleFIN Bridge", and the phone's settings had no such row; nor had they a row
 * for the country, which decides that route. Both rows now stand in the hub, titled with their
 * topic's own name (#1905), the SimpleFIN one only where the installation's route offers it, as the
 * larger screen's menu does. Like Enable Banking's row they are a title and a sentence: the pages
 * themselves are managed on a larger screen.
 *
 * The route is the backend's one answer (`GET /region`), answered here as a server would.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { cleanup, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => ({ enabled: false, credentialId: null }),
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  disableAppLock: vi.fn(),
  isPasskeyAlreadyOnDevice: () => false,
}));

/* No row depends on these answers; one stub answers every read the hub and the views make. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ user: null, logout: vi.fn(), status: { demo_instance: false } }),
}));

const nav = { params: new URLSearchParams() };
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => nav.params,
}));

import { MobileSettings } from "./mobile-settings";
import { answerFetches } from "@/test/network-brake";

type Messages = Record<string, unknown>;
const LOCALES: [string, Messages][] = [
  ["en", en],
  ["nl", nl],
];

/** How each language says where the phone's "manage it elsewhere" views send you. */
const LARGER_SCREEN: Record<string, string> = { en: "larger screen", nl: "groter scherm" };

function label(messages: Messages, key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Messages | undefined)?.[part], messages);
  if (typeof value !== "string") throw new Error(`no message at ${key}`);
  return value;
}

/** What `GET /region` answers for an installation in this country, on this bank route. */
function region(country: string, bankRoute: "simplefin" | "enable_banking" | "import") {
  return {
    country,
    timezone: country === "US" ? "America/New_York" : "Europe/Amsterdam",
    currency: country === "US" ? "USD" : "EUR",
    bank_route: bankRoute,
    first_weekday: country === "US" ? "sun" : "mon",
    price_index: true,
    chosen: true,
    base_currency: country === "US" ? "USD" : "EUR",
    base_currency_fixed: false,
  };
}

async function renderIn(locale: string, messages: Messages) {
  if (locale !== "en") window.localStorage.setItem("balance.locale", locale);
  render(<MobileSettings />);
  await screen.findAllByText(new RegExp(label(messages, "mobile.settingsTitle")));
}

const row = (view: string) => document.querySelector<HTMLElement>(`[data-settings-row="${view}"]`);

beforeEach(() => {
  window.localStorage.clear();
  nav.params = new URLSearchParams();
});
afterEach(() => window.localStorage.clear());

describe.each(LOCALES)("a US installation's phone settings, in %s", (locale, messages) => {
  beforeEach(() => answerFetches({ "/api/v1/region": region("US", "simplefin") }));

  it("draws a SimpleFIN Bridge row and a Country row, each by its page's name", async () => {
    await renderIn(locale, messages);
    const simplefin = await vi.waitFor(() => {
      const found = row("simplefin");
      if (!found) throw new Error("no SimpleFIN row yet");
      return found;
    });
    expect(within(simplefin).getByText(label(messages, "settings.simplefin.title"))).toBeVisible();
    expect(row("region")).not.toBeNull();
    expect(
      within(row("region")!).getByText(label(messages, "settings.region.title")),
    ).toBeVisible();
  });

  it.each([
    ["simplefin", "settings.simplefin.title"],
    ["region", "settings.region.title"],
  ])("opens the %s view under its page's name", async (view, key) => {
    nav.params = new URLSearchParams(`s=${view}`);
    await renderIn(locale, messages);
    expect(screen.getByText(`· ${label(messages, key)}`)).toBeInTheDocument();
    expect(screen.getByText(label(messages, `mobile.genericDesc.${view}`))).toBeInTheDocument();
  });

  it("sends Bank connections to a row the hub draws", async () => {
    nav.params = new URLSearchParams("s=banks");
    await renderIn(locale, messages);
    const notice = await vi.waitFor(() => {
      const found = document.querySelector('[data-bank-route="simplefin"]');
      if (!found) throw new Error("no route sentence yet");
      return found;
    });
    // "… under Settings, SimpleFIN Bridge." — the step after Settings is a row's whole name.
    const settings = label(messages, "mobile.settingsTitle");
    const step = new RegExp(`${settings}, ([^.:]+)`).exec(notice.textContent ?? "")?.[1];
    expect(step, "the sentence names a path under Settings").toBeTruthy();

    cleanup();
    nav.params = new URLSearchParams();
    await renderIn(locale, messages);
    await vi.waitFor(() => {
      const names = Array.from(document.querySelectorAll("[data-settings-row]")).map(
        (drawn) => drawn.querySelector("span span")?.textContent,
      );
      expect(names).toContain(step);
    });
  });

  it("says beside that sentence that the link is set up on a larger screen", async () => {
    nav.params = new URLSearchParams("s=banks");
    await renderIn(locale, messages);
    const notice = await vi.waitFor(() => {
      const found = document.querySelector('[data-bank-route="simplefin"]');
      if (!found) throw new Error("no route sentence yet");
      return found;
    });
    /* The row the sentence names opens a "larger screen" view (#1932), so the phone says so where
       it sends the reader, as its Enable Banking line does; the shared sentence stays one key. */
    let beside = "";
    for (let next = notice.nextElementSibling; next; next = next.nextElementSibling) {
      beside += next.textContent ?? "";
    }
    expect(beside).toContain(label(messages, "settings.simplefin.title"));
    expect(beside).toContain(LARGER_SCREEN[locale]);
  });

  it("introduces Bank connections without Enable Banking (#1936)", async () => {
    nav.params = new URLSearchParams("s=banks");
    await renderIn(locale, messages);
    const notice = await routeSentence("simplefin");
    /* The intro said "Open Banking via Enable Banking" and its 90 days on every installation;
       here the banks link through SimpleFIN Bridge, and nothing in the view names another route. */
    expect(notice.parentElement?.textContent).not.toContain("Enable Banking");
    expect(intro(notice)).toContain(label(messages, "settings.simplefin.title"));
  });
});

describe.each(LOCALES)("a Dutch installation's phone settings, in %s", (locale, messages) => {
  beforeEach(() => answerFetches({ "/api/v1/region": region("NL", "enable_banking") }));

  it("draws the Country row and no SimpleFIN row, as the larger screen's menu", async () => {
    await renderIn(locale, messages);
    await vi.waitFor(() => expect(row("region")).not.toBeNull());
    expect(row("simplefin")).toBeNull();
  });

  it("introduces Bank connections as Enable Banking's, with their 90 days", async () => {
    nav.params = new URLSearchParams("s=banks");
    await renderIn(locale, messages);
    await vi.waitFor(() =>
      expect(screen.getByText(label(messages, "mobile.banksIntro"))).toBeInTheDocument(),
    );
    expect(label(messages, "mobile.banksIntro")).toContain("Enable Banking");
  });
});

describe.each(LOCALES)("a Japanese installation's phone settings, in %s", (locale, messages) => {
  beforeEach(() => answerFetches({ "/api/v1/region": region("JP", "import") }));

  it("introduces Bank connections without Enable Banking (#1936)", async () => {
    nav.params = new URLSearchParams("s=banks");
    await renderIn(locale, messages);
    const notice = await routeSentence("import");
    // Where only a statement import reaches, the intro names no bank link the country lacks.
    expect(notice.parentElement?.textContent).not.toContain("Enable Banking");
    expect(intro(notice)).not.toBe("");
  });
});

/** The route's sentence under the list, once the installation's answer has arrived. */
function routeSentence(route: string): Promise<Element> {
  return vi.waitFor(() => {
    const found = document.querySelector(`[data-bank-route="${route}"]`);
    if (!found) throw new Error("no route sentence yet");
    return found;
  });
}

/** The view's opening paragraph: the first paragraph of the view the route sentence stands in. */
function intro(notice: Element): string {
  return notice.parentElement?.querySelector("p")?.textContent ?? "";
}
