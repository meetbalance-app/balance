import { render, cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * The map was rewritten off `react-leaflet` — Hippocratic-2.1, which we may not pass on under
 * AGPL-3.0 — onto plain `leaflet`, which is BSD-2 and was already a direct dependency.
 *
 * A rewrite like that has one interesting question: does the component still make the same four
 * calls the wrapper was making, and does it now clean up after itself? The wrapper handled teardown;
 * hand-written Leaflet does not, and a map that is never `remove()`d leaves listeners on `window`
 * and marks its container as initialised, so the next mount throws "Map container is already
 * initialized". That is the regression this pins.
 *
 * Leaflet is mocked rather than run: what changed is our wiring, not Leaflet's rendering, and jsdom
 * has no layout for a real map to measure itself against.
 */

const map = {
  on: vi.fn(),
  off: vi.fn(),
  remove: vi.fn(),
};
const tileLayer = { addTo: vi.fn() };
const circleMarker = { addTo: vi.fn() };

vi.mock("leaflet", () => ({
  default: {
    map: vi.fn(() => map),
    tileLayer: vi.fn(() => tileLayer),
    circleMarker: vi.fn(() => circleMarker),
  },
}));
vi.mock("leaflet/dist/leaflet.css", () => ({}));

const { TransactionMapCanvas } = await import("./transaction-map-canvas");
const L = (await import("leaflet")).default;

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("TransactionMapCanvas", () => {
  it("builds the map, the tiles and the pin from plain Leaflet", () => {
    render(<TransactionMapCanvas latitude={52.37} longitude={4.9} city="Amsterdam" />);

    expect(L.map).toHaveBeenCalledTimes(1);
    const options = vi.mocked(L.map).mock.calls[0]![1]!;
    expect(options.center).toEqual([52.37, 4.9]);
    expect(options.zoom).toBe(14);
    expect(options.scrollWheelZoom).toBe(false);

    // The tile layer still carries the attribution string even though Leaflet's own control is off
    // — it is the machine-readable statement of where the tiles come from.
    const [url, tileOptions] = vi.mocked(L.tileLayer).mock.calls[0]!;
    expect(url).toContain("basemaps.cartocdn.com");
    expect(tileOptions!.attribution).toContain("openstreetmap.org/copyright");
    expect(tileOptions!.attribution).toContain("carto.com/attributions");
    expect(tileLayer.addTo).toHaveBeenCalledWith(map);

    expect(vi.mocked(L.circleMarker).mock.calls[0]![0]).toEqual([52.37, 4.9]);
    expect(circleMarker.addTo).toHaveBeenCalledWith(map);

    expect(map.on).toHaveBeenCalledWith("click", expect.any(Function));
  });

  it("removes the map on unmount, or the next mount cannot initialise", () => {
    const view = render(<TransactionMapCanvas latitude={52.37} longitude={4.9} city="Amsterdam" />);
    expect(map.remove).not.toHaveBeenCalled();

    view.unmount();

    expect(map.off).toHaveBeenCalledWith("click", expect.any(Function));
    expect(map.remove).toHaveBeenCalledTimes(1);
  });

  it("opens the location in Google Maps when the map is clicked", () => {
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    render(<TransactionMapCanvas latitude={52.37} longitude={4.9} city="Amsterdam" />);

    const handler = vi
      .mocked(map.on)
      .mock.calls.find(([event]) => event === "click")![1] as () => void;
    handler();

    expect(open).toHaveBeenCalledWith(
      expect.stringContaining("query=52.37,4.9"),
      "_blank",
      "noopener,noreferrer",
    );
    open.mockRestore();
  });
});
