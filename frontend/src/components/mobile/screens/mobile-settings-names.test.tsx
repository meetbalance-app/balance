/**
 * ONE NAME PER PAGE, ON A PHONE TOO (#1905; the owner's decision of 2 October 2026).
 *
 * A row of the phone's settings hub that opens a topic of the register carried a name of its own:
 * the page the desktop calls Filing was "Categorization engine" on a phone, Shops was "Shops &
 * services", Assistant was "AI memory", and in Dutch Sync & matching was "Sync". Her rule is that one
 * page carries no two names, so such a row takes the topic's own label, in the hub and in the bar
 * over the open view, in every language. A row with no topic keeps its name.
 *
 * THE ROWS ARE WRITTEN OUT HERE rather than read from the screen's map, as the demo-lock test does,
 * so a row that drifts back to a name of its own is a red test and not a shorter list; the hub must
 * draw exactly these rows, so a new one has to be placed in one list or the other.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { findSettingsTopic, type SettingsTopicId } from "@/components/settings/registry";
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

/* No row's name depends on an answer; one stub answers every read the hub and the views make. */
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
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

/** Each row that opens a topic of the register, and that topic. */
const NAMED_BY_TOPIC: Record<string, SettingsTopicId> = {
  enable: "enable-banking",
  sync: "sync",
  salary: "salary-cycle",
  cats: "categories",
  rules: "rules",
  merchants: "merchants",
  engine: "categorization",
  notif: "notification-channels",
  applock: "app-lock",
  sessions: "sessions",
  memory: "assistant",
  region: "region",
  system: "system",
  external: "integrations",
};
/* Rows with no page of their own in the register. Bank connections is the list ON the Sync &
   matching page, which it takes its demo lock from, not that page. */
const OWN_NAME = ["banks", "manual", "env"] as const;
/* SimpleFIN Bridge's row stands only where the installation's route offers it (#1932), and the
   region this file answers with nothing is the Netherlands: its name is held where it is drawn, in
   `mobile-settings-bank-route.test.tsx`. */

type Messages = Record<string, unknown>;
const MESSAGES: Record<"en" | "nl", Messages> = { en, nl };
const LOCALES = Object.entries(MESSAGES);

function label(messages: Messages, key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Messages | undefined)?.[part], messages);
  if (typeof value !== "string") throw new Error(`no message at ${key}`);
  return value;
}

function registerTitle(messages: Messages, topic: SettingsTopicId): string {
  const found = findSettingsTopic(topic);
  if (!found) throw new Error(`no topic ${topic} in the register`);
  return label(messages, found.labelKey);
}

/** Draws the screen in a language, and waits until that language is on it. */
async function renderIn(locale: string, messages: Messages) {
  if (locale !== "en") window.localStorage.setItem("balance.locale", locale);
  render(<MobileSettings />);
  await screen.findAllByText(new RegExp(label(messages, "mobile.settingsTitle")));
}

beforeEach(() => {
  // What the open views fetch beyond the hooks mocked above, answered by nothing, as in CI (#1907).
  answerFetches({ "/api/v1/region": NO_ANSWER });
  window.localStorage.clear();
  nav.params = new URLSearchParams();
});
afterEach(() => window.localStorage.clear());

describe.each(LOCALES)("the phone's settings rows in %s", (locale, messages) => {
  it("draws exactly the rows this test places", async () => {
    await renderIn(locale, messages);
    const drawn = Array.from(document.querySelectorAll("[data-settings-row]")).map((row) =>
      row.getAttribute("data-settings-row"),
    );
    expect(drawn.sort()).toEqual([...Object.keys(NAMED_BY_TOPIC), ...OWN_NAME].sort());
  });

  it.each(Object.entries(NAMED_BY_TOPIC))(
    "names the %s row as the register names its topic, %s",
    async (view, topic) => {
      await renderIn(locale, messages);
      const row = document.querySelector<HTMLElement>(`[data-settings-row="${view}"]`);
      expect(row).not.toBeNull();
      expect(within(row!).getByText(registerTitle(messages, topic))).toBeInTheDocument();
    },
  );

  it.each(Object.entries(NAMED_BY_TOPIC))(
    "titles the open %s view with the same name",
    async (view, topic) => {
      nav.params = new URLSearchParams(`s=${view}`);
      await renderIn(locale, messages);
      expect(screen.getByText(`· ${registerTitle(messages, topic)}`)).toBeInTheDocument();
    },
  );

  it.each(OWN_NAME)("keeps the %s row's own name", async (view) => {
    await renderIn(locale, messages);
    const row = document.querySelector<HTMLElement>(`[data-settings-row="${view}"]`);
    expect(row).not.toBeNull();
    expect(within(row!).getByText(label(messages, `mobile.set.${view}`))).toBeInTheDocument();
  });
});

/* The owner's own examples, written out, so the rule above cannot pass by reading the wrong key. */
describe("the names of the decision", () => {
  it.each([
    ["en", "engine", "Filing"],
    ["en", "merchants", "Shops"],
    ["en", "memory", "Assistant"],
    ["nl", "sync", "Sync & matching"],
  ] as const)("in %s the %s row reads %s", async (locale, view, name) => {
    await renderIn(locale, MESSAGES[locale]);
    const row = document.querySelector<HTMLElement>(`[data-settings-row="${view}"]`);
    expect(within(row!).getByText(name)).toBeInTheDocument();
  });
});
