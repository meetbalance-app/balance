"use client";

import { useEffect } from "react";
import { useTheme } from "next-themes";

/**
 * Keep the <meta name="theme-color"> in sync with the in-app theme so the mobile
 * browser UI and Android PWA status bar match the themed top band (light: brand
 * green, dark: espresso brown). Reads the same `--c-statusbar` token as the band,
 * so the two can never drift apart. iOS standalone uses the band itself.
 */
export function ThemeColorMeta() {
  const { resolvedTheme } = useTheme();

  useEffect(() => {
    const rgb = getComputedStyle(document.documentElement).getPropertyValue("--c-statusbar").trim();
    if (!rgb) return;
    let meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) {
      meta = document.createElement("meta");
      meta.setAttribute("name", "theme-color");
      document.head.appendChild(meta);
    }
    meta.setAttribute("content", `rgb(${rgb})`);
  }, [resolvedTheme]);

  return null;
}
