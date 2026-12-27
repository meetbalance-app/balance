import { createRoot } from 'react-dom/client';
import './styles.css';
import { COPY, type Locale } from './copy';
import { Founding } from './components/Founding';
import { FoundingOgCard } from './components/FoundingOgCard';
import { loadUmami } from './umami';

/* Entry for the founding page. Each locale is its own static HTML file
   (/founding/, /founding/nl/, /founding/de/) with a localized <head>; the locale
   is derived from the path. `?og` renders just the share-card for image capture. */
function localeFromPath(): Locale {
  const p = window.location.pathname;
  if (p.includes('/founding/de')) return 'de';
  if (p.includes('/founding/nl')) return 'nl';
  return 'en';
}

const locale = localeFromPath();
const copy = COPY[locale] ?? COPY.en;
const params = new URLSearchParams(window.location.search);
const isOg = params.has('og');

const root = document.getElementById('root')!;
const tree = isOg ? <FoundingOgCard copy={copy} /> : <Founding locale={locale} copy={copy} />;

// The prerendered markup gives crawlers + first paint the full copy; the client then
// re-renders the same tree with createRoot (not hydrateRoot — a captured client-render
// has no SSR text markers to hydrate against). One commit, no flash, fully interactive.
loadUmami();
createRoot(root).render(tree);
