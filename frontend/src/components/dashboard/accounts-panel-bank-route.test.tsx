/**
 * THE ACCOUNTS PANEL SPEAKS OF THE INSTALLATION'S OWN BANK ROUTE (#1932).
 *
 * The panel's lines were written when Enable Banking was the only route: with no link it said
 * "Click 'Link account'", and before the first sync "First link an account via Enable Banking".
 * Where the country's route is SimpleFIN Bridge (the US and Canada) or the statement import
 * (everywhere Enable Banking does not reach), the panel drew no Link account button, so the line
 * pointed at nothing, and it named a provider that does not serve the country. Each route now has
 * its own lines, and a line that names a control names one the panel draws.
 *
 * The route is the backend's one answer (`GET /region`), answered here as a server would.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen, waitFor } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [] }),
}));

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
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

import * as useApi from "@/hooks/use-api";
import { AccountsPanel } from "./accounts-panel";
import { answerFetches } from "@/test/network-brake";

type Messages = Record<string, unknown>;
type Route = "enable_banking" | "simplefin" | "import";
const LOCALES: [string, Messages][] = [
  ["en", en],
  ["nl", nl],
];

function label(messages: Messages, key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Messages | undefined)?.[part], messages);
  if (typeof value !== "string") throw new Error(`no message at ${key}`);
  return value;
}

const COUNTRY: Record<Route, string> = { enable_banking: "NL", simplefin: "US", import: "JP" };

/** What `GET /region` answers for an installation on this bank route. */
function region(route: Route) {
  return {
    country: COUNTRY[route],
    timezone: "UTC",
    currency: "EUR",
    bank_route: route,
    first_weekday: "mon",
    price_index: false,
    chosen: true,
    base_currency: "EUR",
    base_currency_fixed: false,
  };
}

/** A fresh installation: no account, no bank link, no sync yet. */
async function renderEmptyPanel(locale: string, messages: Messages, route: Route) {
  window.localStorage.clear();
  if (locale !== "en") window.localStorage.setItem("balance.locale", locale);
  answerFetches({ "/api/v1/region": region(route) });
  vi.mocked(useApi.useAccounts).mockReturnValue({ data: [], isLoading: false } as never);
  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: { sessions: [] },
    isLoading: false,
  } as never);
  renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
  // The language is in once the bank list's heading reads in it, and the route has arrived once
  // the panel draws its sentence about it (Enable Banking's is the one drawn before it arrives).
  await screen.findByText(label(messages, "accountsPanel.bankLinks"));
  if (route !== "enable_banking") {
    await waitFor(() => {
      if (!document.querySelector(`[data-bank-route="${route}"]`)) throw new Error("no route yet");
    });
  }
}

/** Every control a line of the panel names in quotes: "Click 'Link account'". */
function quotedNames(): string[] {
  return Array.from((document.body.textContent ?? "").matchAll(/'([^']+)'/g), (m) => m[1]!);
}

function control(name: string): HTMLElement | null {
  return screen.queryByRole("button", { name }) ?? screen.queryByRole("link", { name }) ?? null;
}

beforeEach(() => {
  window.localStorage.clear();
});

describe.each(LOCALES)("the accounts panel of a US installation, in %s", (locale, messages) => {
  it("names no Enable Banking, and names SimpleFIN Bridge", async () => {
    await renderEmptyPanel(locale, messages, "simplefin");
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/Enable Banking/);
    expect(text).toMatch(/SimpleFIN Bridge/);
  });

  it("draws the control its text points to, and it opens SimpleFIN Bridge's settings", async () => {
    await renderEmptyPanel(locale, messages, "simplefin");
    const names = quotedNames();
    expect(names.length, "the empty bank list says which control to press").toBeGreaterThan(0);
    for (const name of names) {
      expect(control(name), `the panel draws '${name}'`).not.toBeNull();
    }
    const link = screen.getByRole("link", { name: label(messages, "settings.simplefin.title") });
    expect(link).toHaveAttribute("href", "/settings/simplefin");
  });
});

describe.each(LOCALES)(
  "the accounts panel where only import reaches, in %s",
  (locale, messages) => {
    it("names no Enable Banking, and no control it does not draw", async () => {
      await renderEmptyPanel(locale, messages, "import");
      expect(document.body.textContent ?? "").not.toMatch(/Enable Banking/);
      for (const name of quotedNames()) {
        expect(control(name), `the panel draws '${name}'`).not.toBeNull();
      }
    });
  },
);

describe.each(LOCALES)("the accounts panel of a Dutch installation, in %s", (locale, messages) => {
  it("keeps Link account, and its lines still point at it", async () => {
    await renderEmptyPanel(locale, messages, "enable_banking");
    const names = quotedNames();
    expect(names).toContain(label(messages, "accountsPanel.connectAccount"));
    for (const name of names) {
      expect(control(name), `the panel draws '${name}'`).not.toBeNull();
    }
    expect(document.body.textContent ?? "").toMatch(/Enable Banking/);
  });
});
