/**
 * Insights with AI in Settings → Assistant (brief §12, her settings drawing): a row under the
 * transactions switch, drawn only while a provider is chosen and saved as `assistant_insights` with
 * the section's one Save. Switched on, it says what an explanation is built from, and that sentence
 * follows the transactions switch above it.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";

import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";

const m = vi.hoisted(() => ({
  config: {
    assistant_provider: "anthropic",
    assistant_api_key_anthropic_set: true,
    assistant_api_key_openai_set: false,
    assistant_ollama_url: "",
    assistant_model: "",
    assistant_share_transactions: false,
    assistant_insights: false,
    deployment: "selfhost" as "selfhost" | "cloud",
  },
  save: vi.fn(),
  models: vi.fn(),
}));

vi.mock("@/hooks/use-api", () => ({
  useSystemConfig: () => ({ data: m.config }),
  useUpdateSystemConfig: () => ({ mutateAsync: m.save, isPending: false }),
  useAssistantTest: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAssistantModels: () => ({ mutateAsync: m.models, isPending: false }),
  useAssistantMemory: () => ({ data: [] }),
  useAddMemory: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateMemory: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteMemory: () => ({ mutate: vi.fn(), isPending: false }),
}));

const { AssistantSection } = await import("./assistant");
const { ApiError } = await import("@/lib/api");

const INSIGHTS = "Insights with AI";
const SHARE = "Let the assistant read individual transactions";
const SCOPE = "What the assistant gets to see";
const LINK_LOCAL =
  "This address is refused: it leads to this app itself or to a link-local network.";
const HAS_QUERY =
  "This address is refused: an Ollama address can't contain a query (?) or a fragment (#).";
const QUERY_REFUSED = "The Ollama address must not contain a query (?) or a fragment (#).";

afterEach(() => {
  cleanup();
  m.save.mockReset();
  m.models.mockReset();
  m.config.assistant_provider = "anthropic";
  m.config.assistant_ollama_url = "";
  m.config.assistant_share_transactions = false;
  m.config.assistant_insights = false;
  m.config.deployment = "selfhost";
});

describe("Insights with AI", () => {
  it("is not drawn while no provider is chosen, and is once one is", () => {
    m.config.assistant_provider = "";
    renderWithI18n(<AssistantSection />);
    expect(screen.queryByRole("switch", { name: INSIGHTS })).toBeNull();
    expect(screen.queryByText(INSIGHTS)).toBeNull();
    cleanup();

    m.config.assistant_provider = "anthropic";
    renderWithI18n(<AssistantSection />);
    const insights = screen.getByRole("switch", { name: INSIGHTS });
    expect(insights).toHaveAttribute("aria-checked", "false");
  });

  it("switched on, it makes the page dirty and Save sends assistant_insights", async () => {
    m.save.mockResolvedValue({});
    renderWithI18n(<AssistantSection />);
    const save = screen.getByRole("button", { name: "Save" });
    const insights = screen.getByRole("switch", { name: INSIGHTS });
    expect(save).toBeDisabled();
    expect(screen.queryByText(SCOPE)).toBeNull();

    fireEvent.click(insights);

    expect(insights).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText(SCOPE)).toBeInTheDocument();
    expect(save).toBeEnabled();

    fireEvent.click(save);

    await waitFor(() => expect(m.save).toHaveBeenCalledTimes(1));
    expect(m.save).toHaveBeenCalledWith({ assistant_insights: true });
    expect(await screen.findByText("Assistant settings saved.")).toBeInTheDocument();
  });

  it("says what an explanation is built from, and follows the transactions switch", () => {
    m.config.assistant_insights = true;
    const { container } = renderWithI18n(<AssistantSection />);
    const scope = () => container.querySelector("[data-insights-ai-scope]") as HTMLElement;

    expect(scope().textContent).toContain("stays at the level of the category");
    expect(scope().textContent).not.toContain("shop, amount and date");
    expect(scope().textContent).toContain("They always come from Balance.");

    fireEvent.click(screen.getByRole("switch", { name: SHARE }));

    expect(scope().textContent).toContain("shop, amount and date");
    expect(scope().textContent).not.toContain("stays at the level of the category");
  });
});

describe("Loading the model list", () => {
  const REFUSED =
    "The address leads to this app itself (port 8000 on this machine), which is not allowed as a destination.";

  it("says the address is refused when the server refuses it (#1779)", async () => {
    m.config.assistant_provider = "ollama";
    m.models.mockRejectedValue(new ApiError(422, REFUSED));
    renderWithI18n(<AssistantSection />);

    fireEvent.click(screen.getByRole("button", { name: "Load available models" }));

    expect(
      await screen.findByText(
        "This address is refused: it leads to this app itself or to a link-local network.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(REFUSED)).toBeNull();
    expect(screen.queryByText("Something went wrong. Please try again.")).toBeNull();
    expect(screen.queryByText(HAS_QUERY)).toBeNull();
  });

  it("names the query or fragment in a typed address the server refused (#2069)", async () => {
    m.config.assistant_provider = "ollama";
    m.models.mockRejectedValue(new ApiError(422, QUERY_REFUSED));
    renderWithI18n(<AssistantSection />);

    fireEvent.change(screen.getByPlaceholderText("http://localhost:11434"), {
      target: { value: "http://localhost:11434/#models" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Load available models" }));

    expect(await screen.findByText(HAS_QUERY)).toBeInTheDocument();
    expect(screen.queryByText(LINK_LOCAL)).toBeNull();
  });

  it("names the query in the saved address the server judged when none is typed (#2069)", async () => {
    m.config.assistant_provider = "ollama";
    m.config.assistant_ollama_url = "http://localhost:11434/?x=1";
    m.models.mockRejectedValue(new ApiError(422, QUERY_REFUSED));
    renderWithI18n(<AssistantSection />);

    fireEvent.click(screen.getByRole("button", { name: "Load available models" }));

    expect(await screen.findByText(HAS_QUERY)).toBeInTheDocument();
    expect(screen.queryByText(LINK_LOCAL)).toBeNull();
  });

  it("keeps the general sentence for a failure that gives no reason", async () => {
    m.models.mockRejectedValue(new Error("offline"));
    renderWithI18n(<AssistantSection />);

    fireEvent.click(screen.getByRole("button", { name: "Load available models" }));

    expect(await screen.findByText("Something went wrong. Please try again.")).toBeInTheDocument();
  });
});

describe("Saving a refused Ollama address", () => {
  const REFUSED =
    "The address leads to a link-local network (169.254.0.0/16 or fe80::/10), which is not allowed as a destination.";

  it("says the address is refused, not a generic failure (#1779)", async () => {
    m.config.assistant_provider = "ollama";
    m.save.mockRejectedValue(new ApiError(422, REFUSED));
    renderWithI18n(<AssistantSection />);

    fireEvent.change(screen.getByPlaceholderText("http://localhost:11434"), {
      target: { value: "http://169.254.169.254:11434" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(m.save).toHaveBeenCalledWith({ assistant_ollama_url: "http://169.254.169.254:11434" }),
    );
    expect(
      await screen.findByText(
        "This address is refused: it leads to this app itself or to a link-local network.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(REFUSED)).toBeNull();
    expect(screen.queryByText("Something went wrong. Please try again.")).toBeNull();
    expect(screen.queryByText(HAS_QUERY)).toBeNull();
  });

  it("names the query or fragment when that is why the address is refused (#2069)", async () => {
    m.config.assistant_provider = "ollama";
    m.save.mockRejectedValue(new ApiError(422, QUERY_REFUSED));
    renderWithI18n(<AssistantSection />);

    fireEvent.change(screen.getByPlaceholderText("http://localhost:11434"), {
      target: { value: "http://localhost:11434/?x=1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(m.save).toHaveBeenCalledWith({ assistant_ollama_url: "http://localhost:11434/?x=1" }),
    );
    expect(await screen.findByText(HAS_QUERY)).toBeInTheDocument();
    expect(screen.queryByText(LINK_LOCAL)).toBeNull();
    expect(screen.queryByText(QUERY_REFUSED)).toBeNull();
  });

  it("keeps the general sentence for a save that fails without a reason", async () => {
    m.save.mockRejectedValue(new Error("offline"));
    renderWithI18n(<AssistantSection />);

    fireEvent.click(screen.getByRole("switch", { name: INSIGHTS }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Something went wrong. Please try again.")).toBeInTheDocument();
  });
});

describe("Balance Cloud offers no Ollama (#2328)", () => {
  it("draws the Ollama address field on a self-hosted install", () => {
    m.config.assistant_provider = "ollama";
    renderWithI18n(<AssistantSection />);
    expect(screen.getByText("Ollama server URL")).toBeInTheDocument();
  });

  it("draws no Ollama address field on a cloud tenant, whatever was stored", () => {
    m.config.deployment = "cloud";
    m.config.assistant_provider = "ollama";
    renderWithI18n(<AssistantSection />);
    expect(screen.queryByText("Ollama server URL")).toBeNull();
    expect(screen.queryByText("Ollama (on-box / local)")).toBeNull();
  });

  it("names no Ollama in the hint on a cloud tenant, and a self-hosted box keeps it", () => {
    const hosted = 'Leave on "Local only" to keep everything on this server.';
    const selfHosted = `${hosted} Ollama does the same when it runs on this machine.`;
    m.config.deployment = "cloud";
    const { unmount } = renderWithI18n(<AssistantSection />);
    expect(screen.getByText(hosted)).toBeInTheDocument();
    expect(screen.queryByText(selfHosted)).toBeNull();
    unmount();
    m.config.deployment = "selfhost";
    renderWithI18n(<AssistantSection />);
    expect(screen.getByText(selfHosted)).toBeInTheDocument();
  });

  it("names no Ollama address when the models fail to load on a cloud tenant", async () => {
    m.config.deployment = "cloud";
    m.models.mockResolvedValue({ models: [], error: "HTTP 401" });
    renderWithI18n(<AssistantSection />);
    fireEvent.click(screen.getByRole("button", { name: "Load available models" }));
    expect(
      await screen.findByText("Couldn't load models. Check the API key and try again."),
    ).toBeInTheDocument();
  });
});
