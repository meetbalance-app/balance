/**
 * A NEW CHANNEL DOES NOT SWITCH THE WEEKLY COPILOT DIGEST ON BY ITSELF (#2070).
 *
 * The help promises the digest is off until the reader switches it on. The new-channel form began
 * with every trigger ticked, the digest among them, and ticked them all again after a save, so
 * adding a channel for sync errors also sent the week's figures to a cloud provider every week.
 * Every other trigger stays ticked, the monthly report included.
 *
 * The API is mocked at the module boundary and React Query is real, so what is asserted is the
 * body the form hands `createChannel`.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";

const { listChannels, listPresets, createChannel } = vi.hoisted(() => ({
  listChannels: vi.fn(),
  listPresets: vi.fn(),
  createChannel: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: {
    notifications: {
      listChannels: () => listChannels(),
      listPresets: () => listPresets(),
      createChannel: (body: unknown) => createChannel(body),
    },
  },
}));

import { NotificationChannelsSection } from "./notification-channels";

const EVERY_TRIGGER_BUT_THE_DIGEST = [
  "bank_disconnect",
  "budget",
  "daily_alerts",
  "large_debit",
  "monthly_report",
  "sync_error",
  "token_expiry",
  "upcoming_bill",
];

const sentTriggers = (call: number): string[] =>
  String((createChannel.mock.calls[call]?.[0] as { triggers: string }).triggers)
    .split(",")
    .sort();

async function fillInAndSave(name: string) {
  fireEvent.change(screen.getByPlaceholderText("Ops alerts"), { target: { value: name } });
  fireEvent.change(screen.getByPlaceholderText("discord://webhook_id/webhook_token"), {
    target: { value: "discord://1/2" },
  });
  const save = screen.getByRole("button", { name: "Add channel" });
  await waitFor(() => expect(save).not.toBeDisabled());
  fireEvent.click(save);
}

beforeEach(() => {
  listChannels.mockReset();
  listPresets.mockReset();
  createChannel.mockReset();
  listChannels.mockResolvedValue([]);
  listPresets.mockResolvedValue([]);
  createChannel.mockResolvedValue({ id: 1 });
});

describe("the new-channel form", () => {
  it("starts without the weekly copilot digest, and starts so again after a save", async () => {
    renderWithI18n(<NotificationChannelsSection />);

    await fillInAndSave("Ops alerts");
    await waitFor(() => expect(createChannel).toHaveBeenCalledTimes(1));
    expect(sentTriggers(0)).toEqual(EVERY_TRIGGER_BUT_THE_DIGEST);

    await screen.findByText("Channel added.");
    await fillInAndSave("Second");
    await waitFor(() => expect(createChannel).toHaveBeenCalledTimes(2));
    expect(sentTriggers(1)).toEqual(EVERY_TRIGGER_BUT_THE_DIGEST);
  });

  it("still sends the digest when the reader ticks it", async () => {
    renderWithI18n(<NotificationChannelsSection />);

    fireEvent.click(screen.getByRole("button", { name: "Weekly copilot digest" }));
    await fillInAndSave("Digest");

    await waitFor(() => expect(createChannel).toHaveBeenCalledTimes(1));
    expect(sentTriggers(0)).toEqual([...EVERY_TRIGGER_BUT_THE_DIGEST, "copilot_digest"].sort());
  });

  /* A PRESET IS THE TRIGGERS IT NAMES (#2120, item 4). Choosing one only set its id, the chips kept
     every trigger but the digest, and the server applies a preset only to a body without triggers:
     "Copilot Digest" saved every trigger except the digest. */
  it.each([
    ["Copilot Digest", ["copilot_digest"]],
    ["Ops Guardrail", ["daily_alerts", "sync_error", "token_expiry"]],
  ])("saves the triggers of the preset %s", async (preset, triggers) => {
    listPresets.mockResolvedValue([
      {
        id: "ops_guardrail",
        name: "Ops Guardrail",
        description: "Critical operational health.",
        triggers: "sync_error,token_expiry,daily_alerts",
        supports_push: true,
      },
      {
        id: "copilot_digest",
        name: "Copilot Digest",
        description: "A weekly recap from the copilot.",
        triggers: "copilot_digest",
        supports_push: false,
      },
    ]);
    const user = userEvent.setup({ delay: null });
    renderWithI18n(<NotificationChannelsSection />);

    await user.click(screen.getByRole("combobox", { name: "Preset" }));
    await user.click(await screen.findByRole("option", { name: preset }));
    await fillInAndSave(preset);

    await waitFor(() => expect(createChannel).toHaveBeenCalledTimes(1));
    expect(sentTriggers(0)).toEqual(triggers);
  });
});
