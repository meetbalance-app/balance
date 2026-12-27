import { createRoot } from 'react-dom/client';
import './styles.css';
import { COPY, type Locale } from './copy';
import { Legal } from './components/Legal';
import { LEGAL } from './legal';
import type { LegalPage } from './urls';
import { loadUmami } from './umami';

/* Entry for the three legal pages (#487). Each exists per locale as its own static HTML file —
   /privacy/, /nl/privacy/, /de/privacy/, and the same for /terms/ and /impressum/ — built only
   while its switch is on (config.ts, vite.config.ts). The locale and the page come from the path,
   and the text from `LEGAL`, which holds only the documents that are on. */
const parts = window.location.pathname.split('/').filter(Boolean);
const first = parts[0];
const last = parts[parts.length - 1];
const locale: Locale = first === 'nl' || first === 'de' ? first : 'en';
const page: LegalPage = last === 'terms' || last === 'impressum' ? last : 'privacy';

const doc = LEGAL[page];

loadUmami();
if (doc) createRoot(document.getElementById('root')!).render(<Legal page={page} doc={doc} locale={locale} copy={COPY[locale] ?? COPY.en} />);
