import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { buildIdPlugin } from './scripts/build-id.mjs';
import { openPlaceholders } from './scripts/legal-placeholders.mjs';
import { CLOUD_LEGAL_ENABLED, PRIVACY_ENABLED, WAITLIST_ENABLED } from './src/config';

const root = dirname(fileURLToPath(import.meta.url));

/* A LEGAL PAGE IS AN INPUT ONLY WHILE ITS SWITCH IS ON (src/config.ts, #487): PRIVACY_ENABLED for
   the privacy page, CLOUD_LEGAL_ENABLED for the terms and the imprint. Both off, neither their HTML
   nor the bundle behind it (src/legal-main.tsx) is built, so dist carries no /privacy/, /terms/ or
   /impressum/ and none of their text. scripts/prerender.mjs renders what was built, and
   scripts/check_legal_pages.mjs holds dist to the switches both ways. */
const PRIVACY_INPUT = {
  privacy: resolve(root, 'privacy/index.html'),
  privacyNl: resolve(root, 'nl/privacy/index.html'),
  privacyDe: resolve(root, 'de/privacy/index.html'),
};
/* THE PRIVACY PAGE IS NOT BUILT WHILE ITS TEXT HOLDS A PLACEHOLDER (#487). It goes live on the
   lawyer's text, and until that is in, src/legal.ts carries a marked placeholder for every detail
   and sentence still to come. Flipping PRIVACY_ENABLED before then fails the build here, rather than
   publishing a page that shows `[FULL NAME]`. LEGAL_DRAFT=1 builds it anyway, placeholders marked:
   that is CI's draft build, which proves the page renders, and never a build that ships. */
if (PRIVACY_ENABLED && process.env.LEGAL_DRAFT !== '1') {
  const open = openPlaceholders(readFileSync(resolve(root, 'src/legal.ts'), 'utf8'), 'PRIVACY');
  if (open.length)
    throw new Error(`PRIVACY_ENABLED is on, but the privacy text in src/legal.ts still holds ${open.join(', ')}. The page goes live on the lawyer's text, with no placeholder left (#487).`);
}
/* THE WAITLIST GOES ON ONLY AFTER THE PRIVACY PAGE (#487): its form links to that page (acceptance
   4), and a form that takes an address with no statement to point at is what this issue began with. */
if (WAITLIST_ENABLED && !PRIVACY_ENABLED)
  throw new Error('WAITLIST_ENABLED is on and PRIVACY_ENABLED is off: the waitlist form links to the privacy page, so the waitlist goes on only after it (#487).');
const CLOUD_LEGAL_INPUT = {
  terms: resolve(root, 'terms/index.html'),
  termsNl: resolve(root, 'nl/terms/index.html'),
  termsDe: resolve(root, 'de/terms/index.html'),
  impressum: resolve(root, 'impressum/index.html'),
  impressumNl: resolve(root, 'nl/impressum/index.html'),
  impressumDe: resolve(root, 'de/impressum/index.html'),
};

export default defineConfig({
  // Each built page names the commit it was built from; scripts/smoke_public.sh reads it back from
  // the served pages to catch a box serving an older landing (#1282, scripts/build-id.mjs).
  plugins: [react(), buildIdPlugin(root)],
  build: {
    rollupOptions: {
      // Multi-page: the marketing home and the founding page, each with a per-locale
      // static HTML entry (localized <head> + own URL) so every page is prerendered
      // and indexed on its own and shared links render a per-locale preview card. The
      // locale is derived from the path at runtime (src/main.tsx, founding-main.tsx).
      input: {
        main: resolve(root, 'index.html'),
        mainNl: resolve(root, 'nl/index.html'),
        mainDe: resolve(root, 'de/index.html'),
        founding: resolve(root, 'founding/index.html'),
        foundingNl: resolve(root, 'founding/nl/index.html'),
        foundingDe: resolve(root, 'founding/de/index.html'),
        ...(PRIVACY_ENABLED ? PRIVACY_INPUT : {}),
        ...(CLOUD_LEGAL_ENABLED ? CLOUD_LEGAL_INPUT : {}),
      },
    },
  },
  server: {
    host: '0.0.0.0',
    port: 3100,
    // Dev only: forward the API to the loopback backend so the landing uses the SAME
    // relative /api/v1/… paths it uses in production (where a reverse proxy routes them).
    // Production never runs the vite dev server, so this has no production effect.
    proxy: {
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
    },
  },
  preview: {
    host: '0.0.0.0',
    port: 3100,
    allowedHosts: true,
  },
});
