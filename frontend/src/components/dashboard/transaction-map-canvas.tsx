"use client";

import { useEffect, useRef } from "react";
import L from "leaflet";
import { C } from "@/lib/colors";
import "leaflet/dist/leaflet.css";

interface TransactionMapCanvasProps {
  latitude: number;
  longitude: number;
  city: string;
}

/**
 * PLAIN LEAFLET, BECAUSE THE REACT WRAPPER IS NOT OURS TO PASS ON.
 *
 * This used `react-leaflet` (and, through it, `@react-leaflet/core`), and both are published under
 * the Hippocratic Licence 2.1 — not an OSI licence. It restricts what the software may be USED for
 * and adds arbitration and indemnity terms. AGPL-3.0 §7 forbids adding further restrictions to a
 * work we pass on, so shipping it inside an AGPL frontend bundle is something we cannot license
 * onwards, and the owner's ruling of 16 August 2026 is that it goes.
 *
 * `leaflet` itself is BSD-2-Clause and was already a direct dependency, so the whole cure is here:
 * four imported symbols (`MapContainer`, `TileLayer`, `CircleMarker`, `useMapEvents`) become the
 * four calls the wrapper was making anyway. Nothing new is added to the tree.
 */
export function TransactionMapCanvas({ latitude, longitude, city }: TransactionMapCanvasProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const map = L.map(host, {
      center: [latitude, longitude],
      zoom: 14,
      scrollWheelZoom: false,
      dragging: true,
      zoomControl: false,
      // OFF here and PRINTED below the map instead. Leaflet draws its control in the bottom-right
      // corner, which on this 160px canvas lands underneath the inset shadow that darkens exactly
      // the corners — the credit would be there and unreadable, which is not a credit. The popover
      // footer is outside both the map and the shadow, so that is where it goes.
      attributionControl: false,
    });

    L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
      // Kept on the layer even with the control off: it is the machine-readable statement of where
      // these tiles come from, and a future caller that turns the control on gets it for free.
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
    }).addTo(map);

    L.circleMarker([latitude, longitude], {
      radius: 8,
      // Her ruling of 19 September 2026: the stroke stays the income token, the fill is the third
      // income green, FULL — a fill at 90% is a fourth value nobody can retell.
      color: C.income,
      fillColor: C.income3,
      fillOpacity: 1,
    }).addTo(map);

    const openInGoogleMaps = () => {
      const url = `https://www.google.com/maps/search/?api=1&query=${latitude},${longitude}`;
      window.open(url, "_blank", "noopener,noreferrer");
    };
    map.on("click", openInGoogleMaps);

    host.setAttribute("aria-label", `Map of ${city}`);

    return () => {
      map.off("click", openInGoogleMaps);
      // Leaflet keeps listeners on window and on the container; `remove()` is what gives them back.
      // Without it a re-render leaves the old map alive and the container marked as initialised,
      // and the next `L.map()` on it throws "Map container is already initialized".
      map.remove();
    };
  }, [latitude, longitude, city]);

  return (
    <div className="relative h-40 w-full overflow-hidden rounded-lg">
      <div ref={hostRef} className="relative z-0 h-40 w-full cursor-pointer" />
      <div className="pointer-events-none absolute inset-0 z-[900] rounded-lg shadow-[inset_0_0_40px_rgba(42,37,31,0.6)]" />
    </div>
  );
}
