import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";

import { ApiError } from "@/lib/api";
import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";

/**
 * Nothing is looked up outside any more (#1312): the coordinates come from Balance's own table,
 * and a place it does not hold yet answers 404. That is the ORDINARY case until the places list
 * brings coordinates (#1290), so the map says "not known yet" and asks for no tiles — while a
 * request that actually failed keeps its own sentence, because "not known yet" over a broken
 * server would be a lie.
 */

const { cityCoordinates } = vi.hoisted(() => ({ cityCoordinates: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    api: { ...actual.api, transactions: { ...actual.api.transactions, cityCoordinates } },
  };
});
vi.mock("./transaction-map-canvas", () => ({
  TransactionMapCanvas: ({ city }: { city: string }) => <div data-testid="map-canvas">{city}</div>,
}));

const { TransactionMapPopover } = await import("./transaction-map-popover");

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("TransactionMapPopover", () => {
  it("says the place is not known yet, and draws no map, when the table does not hold it", async () => {
    cityCoordinates.mockRejectedValue(new ApiError(404, "City coordinates not found."));
    renderWithI18n(<TransactionMapPopover city="BARCELONA, Land: ESP" />);

    fireEvent.click(screen.getByRole("button", { name: /BARCELONA, ESP/ }));

    expect(
      await screen.findByText("Balance doesn't know where this place is yet."),
    ).toBeInTheDocument();
    // Her answer of 23 September 2026 (§4): the frame shrinks to the popover's head and one line,
    // instead of a 160px box that reads as a map that did not load.
    expect(screen.getAllByText("BARCELONA, ESP")).toHaveLength(2);
    expect(screen.queryByTestId("map-canvas")).not.toBeInTheDocument();
    // The city alone is asked for; the country only ever narrowed the lookup that left.
    expect(cityCoordinates).toHaveBeenCalledWith("BARCELONA");
  });

  it("keeps the failure sentence for a request that actually failed", async () => {
    cityCoordinates.mockRejectedValue(new ApiError(500, "boom"));
    renderWithI18n(<TransactionMapPopover city="Utrecht" />);

    fireEvent.click(screen.getByRole("button", { name: /Utrecht/ }));

    // A failed request is about the connection, not the place.
    expect(await screen.findByText("Couldn't load the map.")).toBeInTheDocument();
    expect(screen.queryByText(/doesn't know where this place is/)).not.toBeInTheDocument();
  });

  it("draws the map from what the table holds", async () => {
    cityCoordinates.mockResolvedValue({
      query: "Amsterdam",
      city: "Amsterdam",
      latitude: 52.37,
      longitude: 4.9,
      country_code: "NL",
      source: "nominatim",
    });
    renderWithI18n(<TransactionMapPopover city="Amsterdam" />);

    fireEvent.click(screen.getByRole("button", { name: /Amsterdam/ }));

    await waitFor(() => expect(screen.getByTestId("map-canvas")).toBeInTheDocument());
    // The "cache" / "live" badge went with the live lookup: every answer is the table's now.
    expect(screen.queryByText("cache")).not.toBeInTheDocument();
  });
});
