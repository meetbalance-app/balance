import { useEffect, useRef, useState } from 'react';
import { Lockup } from '../Brand';
import { LOCALE_LABEL, type Locale } from '../copy';
import { rememberLocale } from '../components/Shared';
import type { Story } from '../story';
import { HOME_URLS } from '../urls';
import { next } from './glide';
import { onScroll } from './scroll';
import { REPO } from './Ways';

const LOCALES = Object.keys(LOCALE_LABEL) as Locale[];
const CHAPTERS = ['month', 'rooms', 'bank', 'install', 'cloud', 'faq'] as const;

/** The rail everything hangs from: the chapters, and a brass bead under the one the reader is in. */
export function Header({ s, locale }: { s: Story; locale: Locale }) {
  const [at, setAt] = useState(-1);
  const [open, setOpen] = useState(false);
  const bar = useRef<HTMLElement>(null);
  useEffect(() => onScroll(() => {
    let now = -1;
    CHAPTERS.forEach((id, i) => { const el = document.getElementById(id); if (el && el.getBoundingClientRect().top < window.innerHeight * 0.45) now = i; });
    setAt(now);
  }), []);
  useEffect(() => {
    const place = () => {
      const root = bar.current;
      const link = root?.querySelector<HTMLElement>(at < 0 ? '.bar-logo' : `nav [href="#${CHAPTERS[at]}"]`);
      if (!root || !link) return;
      const b = link.getBoundingClientRect();
      // Where the chapters are behind the button, the bead goes along the rail instead.
      const shown = b.width > 0;
      root.style.setProperty('--bead', shown ? `${at < 0 ? b.left + 8 : b.left + b.width / 2}px` : `${10 + ((at + 1) / CHAPTERS.length) * 80}%`);
    };
    place();
    document.fonts?.ready.then(place).catch(() => {});
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [at]);
  useEffect(() => {
    if (!open) return;
    const shut = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', shut);
    return () => window.removeEventListener('keydown', shut);
  }, [open]);
  const chapters = CHAPTERS.map((id, i) => <a key={id} href={`#${id}`} aria-current={i === at ? 'location' : undefined} onClick={() => setOpen(false)}>{s.nav[id]}</a>);
  const languages = LOCALES.map((l) => <a key={l} href={HOME_URLS[l]} hrefLang={l} data-umami-event="language-switch" data-umami-event-lang={l} aria-current={l === locale ? 'page' : undefined} onClick={() => rememberLocale(l)}>{LOCALE_LABEL[l]}</a>);
  const code = <a className="bar-code" href={REPO} target="_blank" rel="noopener noreferrer" data-umami-event="github">GitHub</a>;
  const founder = <button type="button" className="bar-founder" popoverTarget="founder" onClick={() => setOpen(false)}>{s.founder.head}</button>;
  return (
    <header className={`bar ${open ? 'is-open' : ''}`} ref={bar}>
      <a href="#top" className="bar-logo" aria-label="Balance" onClick={() => setOpen(false)}><Lockup size={24} stroke="currentColor" color="currentColor" /></a>
      <nav aria-label={s.nav.menu}>{chapters}</nav>
      <div className="bar-end"><span className="bar-langs">{languages}</span>{founder}{code}</div>
      <button type="button" className="bar-menu" aria-expanded={open} aria-controls="chapters" onClick={() => setOpen(!open)}>{at >= 0 && !open ? s.nav[CHAPTERS[at]] : s.nav.menu}<i aria-hidden="true" /></button>
      <i className="bar-bead" aria-hidden="true" />
      <div className="bar-sheet" id="chapters" hidden={!open}>{chapters}<p>{languages}{founder}{code}</p></div>
    </header>
  );
}

/** That there is more below: a bead that runs down its thread. With words on the first screen. */
export function Cue({ s }: { s: Story }) {
  const [where, setWhere] = useState<'first' | 'part' | 'end'>('first');
  useEffect(() => onScroll(() => {
    const rest = document.querySelector('[data-scene="rest"]')?.getBoundingClientRect().top ?? 1e6;
    setWhere(window.scrollY < window.innerHeight * 0.12 ? 'first' : rest > window.innerHeight * 0.9 ? 'part' : 'end');
  }), []);
  return (
    <button type="button" className={`cue is-${where}`} aria-label={s.hero.scroll} tabIndex={where === 'end' ? -1 : 0} onClick={next}>
      <span>{s.hero.scroll}</span><i aria-hidden="true" />
    </button>
  );
}
