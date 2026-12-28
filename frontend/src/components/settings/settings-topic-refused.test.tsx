/**
 * A settings page whose configuration is refused, as the demo refuses it, with the real query
 * behind it: `isPending` comes back when the topic's own card asks again, and the page that waited
 * on it took itself away and asked without end. The demo's lock keeps what is behind it out of
 * reach.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "@testing-library/react";

import { renderWithI18n as render, screen } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import { ApiError, api } from "@/lib/api";
import { SettingsTopicPage } from "./settings-topic-page";

vi.mock("next/navigation", () => ({
  notFound: vi.fn(),
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ status: { demo_instance: true } }) }));

describe("a settings page whose configuration is refused", () => {
  const refuse = () => Promise.reject(new ApiError(403, "Not available in the demo."));
  beforeEach(() => {
    vi.spyOn(api.region, "read").mockImplementation(refuse);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 403 })),
    );
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("stands, behind the demo's line, and does not keep asking", async () => {
    render(<SettingsTopicPage topicId="trusted-proxies" />);
    const line = await screen.findByText(en.settings.demoLocked);
    await act(() => new Promise((done) => setTimeout(done, 300)));
    expect(line, "still the same page").toBeInTheDocument();
    const asked = vi.mocked(fetch).mock.calls.filter(([url]) => /system\/config/.test(String(url)));
    expect(asked.length).toBeLessThan(4);
  });

  it("keeps the card behind the line out of reach", async () => {
    render(<SettingsTopicPage topicId="enable-banking" />);
    const line = await screen.findByText(en.settings.demoLocked);
    const refused = await screen.findByText(en.common.loadError);
    expect(refused.closest("[inert]")).not.toBeNull();
    expect(line.closest("[inert]")).toBeNull();
  });
});
