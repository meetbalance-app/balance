/**
 * A Balance Cloud tenant's System page (#2208): the hosting side runs the machine, so the restart
 * and the proxy/certificate facts leave the page, and the erase request joins it behind the step-up.
 * The backup stays the reader's. On a self-hosted box nothing moves.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SETTINGS_TOPIC_LIST, isTopicOffered } from "../registry";

let deployment: "selfhost" | "cloud" | undefined;
let requestedAt: string | null = null;
let health: { storage: { disk_used_pct?: number; disk_free_bytes?: number } } | undefined;
const requestErase = vi.fn();

vi.mock("@/hooks/use-api", () => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  return {
    useSystemVersion: stub,
    useSystemHealth: () => ({ data: health, isLoading: false }),
    useSyncStatus: stub,
    useFxRates: stub,
    useFxRefresh: stub,
    useDownloadOnlineBackup: stub,
    useRestartBackend: stub,
    useUpdateCheck: stub,
    useUpdateStatus: stub,
    useApplyUpdate: stub,
    useRestoreBackup: stub,
    useSystemConnection: stub,
    useRecoveryKeyStatus: stub,
    useMakeRecoveryKey: stub,
    useSystemConfig: () => ({ data: deployment ? { deployment } : undefined }),
    useEraseRequest: () => ({ data: { requested_at: requestedAt } }),
    useRequestErase: () => ({ mutateAsync: requestErase, isPending: false }),
  };
});

import { SystemSection } from "./system";

beforeEach(() => {
  deployment = undefined;
  requestedAt = null;
  health = undefined;
  requestErase.mockReset();
});

describe("Settings → System on a cloud tenant", () => {
  it("keeps the backup, drops the restart, and offers the erase request", () => {
    deployment = "cloud";
    render(<SystemSection />);
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restart" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask for erasure" })).toBeInTheDocument();
  });

  it("asks only from the step-up panel, with the password and the code", async () => {
    deployment = "cloud";
    requestErase.mockResolvedValue({ requested_at: "2026-10-10T14:03:11Z" });
    render(<SystemSection />);
    fireEvent.click(screen.getByRole("button", { name: "Ask for erasure" }));
    expect(requestErase).not.toHaveBeenCalled();
    const panel = screen.getByRole("dialog", { name: "Erase my account" });
    fireEvent.change(within(panel).getByLabelText("Current password"), {
      target: { value: "pw-2208" },
    });
    fireEvent.change(within(panel).getByLabelText("Verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Ask for erasure" }));
    await waitFor(() =>
      expect(requestErase).toHaveBeenCalledWith({ currentPassword: "pw-2208", totpCode: "123456" }),
    );
  });

  it("says since when once the erase was asked, and offers it no second time", () => {
    deployment = "cloud";
    requestedAt = "2026-10-10T14:03:11Z";
    render(<SystemSection />);
    expect(screen.getByText(/Balance Cloud removes everything/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ask for erasure" })).not.toBeInTheDocument();
  });

  it("moves nothing on a self-hosted box", () => {
    deployment = "selfhost";
    render(<SystemSection />);
    expect(screen.getByRole("button", { name: "Restart" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ask for erasure" })).not.toBeInTheDocument();
  });

  it("names no memory, database file or node disk on a cloud tenant (#2330)", () => {
    deployment = "cloud";
    render(<SystemSection />);
    expect(screen.queryByText("Memory")).not.toBeInTheDocument();
    expect(screen.queryByText("DB file")).not.toBeInTheDocument();
    expect(screen.queryByText("Disk")).not.toBeInTheDocument();
    expect(screen.getByText("Migration head")).toBeInTheDocument();
  });

  it("shows a cloud tenant's disk once the hosting side gives its quota (#2330)", () => {
    deployment = "cloud";
    health = { storage: { disk_used_pct: 25, disk_free_bytes: 3 * 1024 ** 3 } };
    render(<SystemSection />);
    expect(screen.getByText("Disk")).toBeInTheDocument();
    expect(screen.getByText("25% used · 3.0 GB free")).toBeInTheDocument();
    expect(screen.queryByText("Memory")).not.toBeInTheDocument();
  });

  it("keeps memory, disk and the database file on a self-hosted box (#2330)", () => {
    deployment = "selfhost";
    render(<SystemSection />);
    expect(screen.getByText("Memory")).toBeInTheDocument();
    expect(screen.getByText("Disk")).toBeInTheDocument();
    expect(screen.getByText("DB file")).toBeInTheDocument();
  });

  it("leaves the proxy topic out of the menu on a cloud tenant only, and keeps the activity log", () => {
    const hidden = SETTINGS_TOPIC_LIST.filter((t) => !isTopicOffered(t, "enable_banking", "cloud"));
    expect(hidden.map((t) => t.id).sort()).toEqual(["simplefin", "trusted-proxies"]);
    const selfhost = SETTINGS_TOPIC_LIST.filter(
      (t) => !isTopicOffered(t, "enable_banking", "selfhost"),
    );
    expect(selfhost.map((t) => t.id)).toEqual(["simplefin"]);
  });
});
