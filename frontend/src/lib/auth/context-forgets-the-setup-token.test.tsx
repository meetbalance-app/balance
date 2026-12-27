/**
 * Once the status says setup is complete, this tab keeps no activation link (#2625).
 *
 * The setup form forgets the token when its own confirm succeeds; an old welcome link opened later,
 * on an installation set up long since, put its token in this tab's storage and left it there. The
 * status read now drops it whenever it says setup is complete, and keeps it while setup is open.
 */
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

import { forgetSetupToken, holdSetupToken, setupTokenState } from "@/lib/auth/setup-token";
import { AuthProvider, useAuth } from "./context";

const TOKEN = "d".repeat(32) + "0123456789abcdef0123456789abcdef"; // a fixture, not a real token
const STATUS = {
  authenticated: false,
  username: null,
  totp_enabled: false,
  demo_instance: false,
  setup_token_required: true,
};

function answer(body: unknown): Promise<Response> {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { "content-type": "application/json" },
    }),
  );
}

let setupComplete: boolean;
let client: QueryClient;
function wrapper({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  client = new QueryClient();
  forgetSetupToken();
  window.sessionStorage.clear();
  window.sessionStorage.setItem("balance.setup-token", TOKEN);
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.endsWith("/auth/status")) return answer({ ...STATUS, setup_complete: setupComplete });
      return Promise.resolve(new Response(null, { status: 401 }));
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  forgetSetupToken();
  window.sessionStorage.clear();
});

describe("the activation link after setup", () => {
  it("is forgotten once the status says setup is complete", async () => {
    setupComplete = true;
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.status?.setup_complete).toBe(true));
    expect(setupTokenState()).toBe("none");
    expect(window.sessionStorage.getItem("balance.setup-token")).toBeNull();
  });

  it("keeps a reset link held while a read saying setup is complete was out (#2628)", async () => {
    let reply: ((body: unknown) => void) | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        if (url.endsWith("/auth/status")) {
          return new Promise<Response>((resolve) => {
            reply = (body) => resolve(answer(body));
          });
        }
        return Promise.resolve(new Response(null, { status: 401 }));
      }),
    );
    window.sessionStorage.clear();
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(reply).not.toBeNull());
    holdSetupToken("r".repeat(43));
    reply!({ ...STATUS, setup_complete: true });
    await waitFor(() => expect(result.current.status?.setup_complete).toBe(true));
    expect(setupTokenState()).toBe("held");
    window.localStorage.clear();
  });

  it("is kept while setup is still open", async () => {
    setupComplete = false;
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.status?.setup_complete).toBe(false));
    expect(setupTokenState()).toBe("held");
  });
});
