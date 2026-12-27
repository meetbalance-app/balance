/**
 * The owner's waitlist screen (#2080). The server proves what the list holds and that every read is
 * logged (`test_waitlist_admin.py`); what this holds is the screen's side of it: a search is sent
 * when it is submitted and not per keystroke (every request is a logged look at the addresses), an
 * erasure asks first, the export is the server's file, the launch mail waits for all three
 * languages, and an installation without the landing says so.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import type { WaitlistLaunchResult, WaitlistOverview } from "@/lib/types";

const erase = vi.fn();
const lookup = vi.fn();
const send = vi.fn();
const confirmAnswer = { current: true };
const state: { overview: WaitlistOverview | undefined; error: unknown } = {
  overview: undefined,
  error: null,
};
const asked: string[] = [];

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => () => Promise.resolve(confirmAnswer.current),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useWaitlist: (q: string) => {
      asked.push(q);
      return { data: state.overview, error: state.error, isError: state.error !== null };
    },
    useWaitlistUnsubscribes: () => ({
      data: { total: 2, months: [{ month: "2026-09", count: 2 }] },
    }),
    useEraseWaitlistSignup: () => ({ mutate: erase, isPending: false, isError: false }),
    useWaitlistLookup: () => ({
      mutate: lookup,
      reset: vi.fn(),
      isPending: false,
      data: undefined,
    }),
    useSendLaunchMail: () => ({ mutate: send, isPending: false, isError: false, error: null }),
  };
});

import { WaitlistPage } from "./waitlist-page";

const OVERVIEW: WaitlistOverview = {
  items: [
    { id: 4, email: "anna@example.com", locale: "nl", confirmed_at: "2026-09-30T10:00:00" },
    { id: 7, email: "bert@example.org", locale: "de", confirmed_at: "2026-10-01T09:00:00" },
  ],
  total: 2,
  pending: 3,
  unsubscribed: 2,
  launch_mailed: 0,
  launch_waiting: 2,
};

beforeEach(() => {
  erase.mockClear();
  lookup.mockClear();
  send.mockReset();
  asked.length = 0;
  confirmAnswer.current = true;
  state.overview = OVERVIEW;
  state.error = null;
});

describe("the waitlist screen", () => {
  it("lists the confirmed addresses with their language and the counters", () => {
    render(<WaitlistPage />);
    const anna = document.querySelector('[data-waitlist-row="4"]')!;
    expect(anna.textContent).toContain("anna@example.com");
    expect(anna.textContent).toContain("Dutch");
    expect(document.querySelector('[data-waitlist-row="7"]')!.textContent).toContain("German");
    const counts = document.querySelector("[data-waitlist-counts]")!.textContent;
    expect(counts).toContain("2 confirmed");
    expect(counts).toContain("3 waiting for their click");
    expect(counts).toContain("2 unsubscribed");
  });

  it("sends a search when it is submitted, not per keystroke", () => {
    render(<WaitlistPage />);
    const box = screen.getByRole("searchbox", { name: "Search for part of an address" });
    fireEvent.change(box, { target: { value: "ann" } });
    fireEvent.change(box, { target: { value: "anna" } });
    expect(asked.filter((q) => q !== "")).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(asked.at(-1)).toBe("anna");
    expect(new Set(asked)).toEqual(new Set(["", "anna"]));
  });

  it("asks before an erasure and erases only on yes", async () => {
    render(<WaitlistPage />);
    const row = document.querySelector('[data-waitlist-row="7"]')!;
    confirmAnswer.current = false;
    fireEvent.click(row.querySelector("button")!);
    await waitFor(() => expect(erase).not.toHaveBeenCalled());

    confirmAnswer.current = true;
    fireEvent.click(row.querySelector("button")!);
    await waitFor(() => expect(erase).toHaveBeenCalledWith(7));
  });

  it("exports the server's file", () => {
    render(<WaitlistPage />);
    const link = screen.getByRole("link", { name: "Export CSV" });
    expect(link.getAttribute("href")).toBe("/api/v1/system/waitlist/export.csv");
  });

  it("says when this installation runs no landing", () => {
    state.overview = undefined;
    state.error = new ApiError(404, "Not Found");
    render(<WaitlistPage />);
    expect(screen.getByText(/does not run the landing page/)).toBeTruthy();
    expect(document.querySelector("[data-waitlist-row]")).toBeNull();
  });

  it("sends the launch mail only with all three languages filled in, after a yes", async () => {
    render(<WaitlistPage />);
    const button = screen.getByRole("button", { name: "Send to 2 addresses" });
    expect((button as HTMLButtonElement).disabled).toBe(true);

    for (const language of ["English", "Dutch", "German"]) {
      fireEvent.change(screen.getByRole("textbox", { name: `Subject (${language})` }), {
        target: { value: `Open (${language})` },
      });
      expect((button as HTMLButtonElement).disabled).toBe(true);
      fireEvent.change(screen.getByRole("textbox", { name: `Text (${language})` }), {
        target: { value: "It is open." },
      });
    }
    expect((button as HTMLButtonElement).disabled).toBe(false);

    fireEvent.click(button);
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    const texts = send.mock.calls[0]![0] as Record<string, { subject: string; body: string }>;
    expect(Object.keys(texts).sort()).toEqual(["de", "en", "nl"]);
    expect(texts.nl).toEqual({ subject: "Open (Dutch)", body: "It is open." });
  });

  it("names the mails the server did not take this time apart from the refused (#2174)", async () => {
    // A relay that refuses every recipient on policy refuses no mailbox for good: the line said
    // "refused 0", as after a run with nothing wrong.
    send.mockImplementation(
      (_texts: unknown, options: { onSuccess: (result: WaitlistLaunchResult) => void }) =>
        options.onSuccess({ sent: 0, failed: 0, deferred: 2, remaining: 2 }),
    );
    render(<WaitlistPage />);
    for (const language of ["English", "Dutch", "German"]) {
      fireEvent.change(screen.getByRole("textbox", { name: `Subject (${language})` }), {
        target: { value: "Open" },
      });
      fireEvent.change(screen.getByRole("textbox", { name: `Text (${language})` }), {
        target: { value: "It is open." },
      });
    }
    fireEvent.click(screen.getByRole("button", { name: "Send to 2 addresses" }));

    const line = await screen.findByRole("status");
    expect(line.textContent).toBe(
      "Sent 0 · refused for good 0 · not accepted now 2 · still to go 2",
    );
  });

  it("counts the rows the launch mail found gone for good with the mailed, not as reached (#2174)", () => {
    // A mailbox refused for good keeps its launch stamp, so the server's count holds it.
    state.overview = { ...OVERVIEW, launch_mailed: 3 };
    render(<WaitlistPage />);
    const line = screen.getByText(/still to go 2$/);
    expect(line.textContent).toBe("Mailed or refused for good 3 · still to go 2");
    expect(line.textContent).not.toContain("Reached");
  });

  it("looks an address up among the unsubscribed", () => {
    render(<WaitlistPage />);
    fireEvent.change(screen.getByRole("textbox", { name: "Did this address unsubscribe?" }), {
      target: { value: " left@example.com " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(lookup).toHaveBeenCalledWith("left@example.com");
  });
});
