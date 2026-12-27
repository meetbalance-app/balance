/**
 * A new API key is made behind the step-up (#1584): Create opens the panel instead of making the
 * key, and the key is made from the panel with the name and the rights chosen on the card plus the
 * password and the code — then shown once, as before. And its expiry is read as the UTC the server
 * stores (#2118).
 */
import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { ApiKeyCreated } from "@/lib/types";
import { parseBareStampsInAmsterdamSummer } from "@/test/reader-clock";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
// The topic's state line and badge go into the chrome's context, not the DOM, so the hook is watched.
const { topicState } = vi.hoisted(() => ({ topicState: vi.fn() }));
vi.mock("@/components/settings/settings-chrome", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/settings/settings-chrome")>()),
  useSettingsTopicState: (state: unknown) => topicState(state),
}));

import { ApiKeysSection } from "./api-keys";

/* Placeholders, not key-shaped: a key-shaped literal is what the secret scan looks for. */
const CREATED: ApiKeyCreated = {
  id: 7,
  name: "home-assistant",
  key_prefix: "aaaaaaaaaaaa",
  scopes: ["read"],
  is_active: true,
  last_used_at: null,
  expires_at: null,
  created_at: "2026-09-26T08:00:00",
  updated_at: "2026-09-26T08:00:00",
  plaintext_key: "aaaaaaaaaaaa-shown-once",
};

let createKey: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  createKey = vi.fn().mockResolvedValue(CREATED);
  vi.mocked(useApi.useApiKeys).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useApiKeys>);
  vi.mocked(useApi.useCreateApiKey).mockReturnValue({
    mutateAsync: createKey,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useCreateApiKey>);
});

describe("creating an API key", () => {
  it("asks for the password and the code before the key is made, then shows it once", async () => {
    renderWithI18n(<ApiKeysSection />);
    fireEvent.click(screen.getByRole("button", { name: "Create new key" }));
    fireEvent.change(screen.getByLabelText("Name (e.g. home-assistant)"), {
      target: { value: "home-assistant" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    // Nothing is made yet: the step-up comes first.
    const panel = await screen.findByRole("dialog", { name: "Create an API key" });
    expect(createKey).not.toHaveBeenCalled();
    fireEvent.change(within(panel).getByLabelText("Current password"), {
      target: { value: "pw-1584" },
    });
    fireEvent.change(within(panel).getByLabelText("Verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Create" }));

    await waitFor(() =>
      expect(createKey).toHaveBeenCalledWith({
        name: "home-assistant",
        scopes: ["read"],
        current_password: "pw-1584",
        totp_code: "123456",
      }),
    );
    expect(await screen.findByText(CREATED.plaintext_key)).toBeInTheDocument();
  });
});

/* THE EXPIRY IS NAIVE UTC (#2118, item 4). The backend stores and compares `expires_at` in UTC
   without a zone, so a browser in Amsterdam that parsed the bare stamp as local time showed a key
   as Expired up to two hours before the server stops taking it. */
describe("an API key's expiry", () => {
  const KEY = { ...CREATED, expires_at: "2026-10-05T12:00:00" };
  let undoParse: () => void = () => undefined;

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    undoParse = parseBareStampsInAmsterdamSummer();
    vi.mocked(useApi.useApiKeys).mockReturnValue({
      data: [KEY],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useApiKeys>);
  });

  afterEach(() => {
    undoParse();
    vi.useRealTimers();
  });

  it("is not shown as expired an hour before the server's expiry, read in Amsterdam", () => {
    vi.setSystemTime(new Date("2026-10-05T11:00:00Z"));
    renderWithI18n(<ApiKeysSection />);
    expect(screen.getByText(KEY.name)).toBeInTheDocument();
    expect(screen.queryByText("Expired")).toBeNull();
    expect(topicState).toHaveBeenLastCalledWith({ line: "1 key" });
  });

  it("is shown as expired once the server's expiry has passed", () => {
    vi.setSystemTime(new Date("2026-10-05T12:30:00Z"));
    renderWithI18n(<ApiKeysSection />);
    expect(screen.getByText("Expired")).toBeInTheDocument();
    expect(topicState).toHaveBeenLastCalledWith({
      badge: "1 expired",
      line: "1 key",
      tone: "error",
    });
  });
});
