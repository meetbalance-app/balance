"use client";

import dynamic from "next/dynamic";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MapPin } from "lucide-react";
import { useCityCoordinates } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { useDismissable } from "@/lib/use-dismissable";

const TransactionMapCanvas = dynamic(
  () => import("./transaction-map-canvas").then((mod) => mod.TransactionMapCanvas),
  {
    ssr: false,
    loading: () => <div className="h-40 w-full animate-pulse rounded-lg bg-bg-elevated" />,
  },
);

interface TransactionMapPopoverProps {
  city: string;
}

// Banks append the country to foreign card locations as "CITY, Land: XXX"
// (XXX = ISO alpha-3, e.g. "BARCELONA, Land: ESP"). Split it so the city is looked up by its
// own name, with the country kept for the label only.
function parseCityCountry(raw: string): { city: string; countryCode?: string } {
  const match = raw.match(/^(.*?),\s*land:\s*([a-z]{2,3})\b/i);
  if (match) {
    // Both capture groups are mandatory (no `?`/`|`), so a truthy match guarantees them.
    return { city: match[1]!.trim(), countryCode: match[2]!.trim() };
  }
  return { city: raw.trim() };
}

const POPOVER_WIDTH = 300;
const POPOVER_EST_HEIGHT = 210;
const VIEWPORT_EDGE = 8;
const GAP = 6;

export function TransactionMapPopover({ city }: TransactionMapPopoverProps) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; width: number } | null>(null);
  const triggerRef = useRef<HTMLDivElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);

  const { city: placeCity, countryCode } = parseCityCountry(city);
  const displayLabel = countryCode ? `${placeCity}, ${countryCode.toUpperCase()}` : placeCity;
  const { data, isLoading, isError } = useCityCoordinates(placeCity, open);

  const clearCloseTimer = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  const scheduleClose = () => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false);
      closeTimerRef.current = null;
    }, 180);
  };

  // Anchor the popover to the trigger with fixed positioning: align its left edge
  // to the trigger, drop it below, flip above when there's no room, and clamp it
  // to the viewport so it never overhangs the card or gets clipped by scroll.
  useLayoutEffect(() => {
    if (!open || !triggerRef.current) return;

    const reposition = () => {
      const trigger = triggerRef.current;
      if (!trigger) return;
      const rect = trigger.getBoundingClientRect();
      const width = Math.min(POPOVER_WIDTH, window.innerWidth - VIEWPORT_EDGE * 2);
      const left = Math.min(
        Math.max(rect.left, VIEWPORT_EDGE),
        window.innerWidth - width - VIEWPORT_EDGE,
      );
      const belowTop = rect.bottom + GAP;
      const top =
        belowTop + POPOVER_EST_HEIGHT > window.innerHeight - VIEWPORT_EDGE
          ? Math.max(VIEWPORT_EDGE, rect.top - POPOVER_EST_HEIGHT - GAP)
          : belowTop;
      setCoords({ top, left, width });
    };

    reposition();
    window.addEventListener("scroll", reposition, true);
    window.addEventListener("resize", reposition);
    return () => {
      window.removeEventListener("scroll", reposition, true);
      window.removeEventListener("resize", reposition);
    };
  }, [open]);

  useDismissable({ open, onClose: () => setOpen(false), inside: [triggerRef, popoverRef] });

  useEffect(() => {
    return () => clearCloseTimer();
  }, []);

  return (
    <div
      ref={triggerRef}
      className="relative inline-flex"
      onMouseEnter={() => {
        clearCloseTimer();
        setOpen(true);
      }}
      onMouseLeave={scheduleClose}
    >
      <button
        type="button"
        onClick={() => {
          clearCloseTimer();
          setOpen((v) => !v);
        }}
        className="inline-flex items-center gap-1.5 rounded-input border border-border bg-bg-elevated px-2 py-1 text-[11.5px] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
      >
        <MapPin size={12} className="text-accent" />
        <span className="truncate max-w-[180px]">{displayLabel}</span>
      </button>

      {open &&
        coords &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={popoverRef}
            style={{ position: "fixed", top: coords.top, left: coords.left, width: coords.width }}
            className="z-[60] rounded-xl border border-border bg-bg-surface p-2 shadow-lg"
            onMouseEnter={clearCloseTimer}
            onMouseLeave={scheduleClose}
          >
            {isLoading ? (
              <div className="h-40 w-full animate-pulse rounded-lg bg-bg-elevated" />
            ) : isError || !data ? (
              // Two different sentences, because they are two different facts (#1312). A place
              // Balance's own table does not hold yet is the ordinary case until the places list
              // brings coordinates (#1290) — nothing is looked up outside any more. A failed
              // request is about the connection, not the place, and says so.
              //
              // THE FRAME SHRINKS (the designer's answer of 23 September 2026, §4). A popover is free
              // in height, and a 160px box holding one line reads every time as a map that did not
              // load. So the popover keeps its head — the place and the country — and one line of
              // text stands where the map would be.
              <div className="px-1 py-0.5">
                <div className="truncate text-[11.5px] text-text-primary">{displayLabel}</div>
                {/* 13px in the secondary ink — her drawing of 24 September (12.5 rounds up to 13). */}
                <p className="mt-0.5 text-[13px] text-text-secondary">
                  {isError
                    ? t("transactions.mapCouldNotLoad")
                    : t("transactions.mapPlaceNotKnownYet")}
                </p>
              </div>
            ) : (
              <>
                <TransactionMapCanvas
                  latitude={data.latitude}
                  longitude={data.longitude}
                  city={data.city}
                />
                <div className="mt-1.5 truncate text-[10.5px] text-text-muted">{data.city}</div>
                {/* THE CREDIT, WHERE IT CAN BE READ. The tiles are OpenStreetMap data served by
                  CARTO, and both ask for visible attribution; the coordinates behind the pin come
                  from Balance's own table, which nothing outside fills any more (#1312) — its
                  older rows were looked up in that same database. Leaflet's own control was
                  switched off and nothing replaced it, so we were showing the data and naming no one.

                  Not translated, and deliberately: the link text and the hrefs are the legally
                  load-bearing part, and this project has already had DeepL turn `{pages}` into
                  "website" across thirteen locales. A licence notice is not copy. */}
                {/* eslint-disable no-restricted-syntax -- A licence notice is not UI copy. The
                  hrefs and the names they carry are the legally load-bearing part of ODbL's and
                  CARTO's attribution requirement, and this project has already had a machine
                  translation turn `{pages}` into "website" across thirteen locales. Routing a
                  credit through twenty-two translated keys puts the one string that must stay
                  exact in the one pipeline known to corrupt strings. OSM's own guidance permits a
                  localised credit; it does not require one. */}
                <div className="mt-0.5 text-[9px] leading-[1.4] text-text-muted">
                  &copy;{" "}
                  <a
                    href="https://www.openstreetmap.org/copyright"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline underline-offset-2 hover:text-text-secondary"
                  >
                    OpenStreetMap
                  </a>{" "}
                  contributors &middot;{" "}
                  <a
                    href="https://carto.com/attributions"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline underline-offset-2 hover:text-text-secondary"
                  >
                    CARTO
                  </a>
                </div>
                {/* eslint-enable no-restricted-syntax */}
              </>
            )}
          </div>,
          document.body,
        )}
    </div>
  );
}
