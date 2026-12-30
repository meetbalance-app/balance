import type { Copy, Locale } from '../copy';
import { CLOUD_LEGAL_ENABLED, PRIVACY_ENABLED } from '../config';
import { Lockup } from '../Brand';
import { rememberLocale } from '../components/Shared';
import { ADDRESS } from '../components/WaitlistForm';
import { LOCALE_LABEL } from '../copy';
import type { Story } from '../story';
import { HOME_URLS, IMPRESSUM_URLS, PRIVACY_URLS, TERMS_URLS } from '../urls';
import { Install } from './Install';
import { REPO } from './Ways';
import { Head } from './Head';
import { fill } from './money';

/** Where somebody contributes, opened on a one-time amount; `&amount=` fills one in. The three are
    the owner's of September 2026, in the dollars GitHub Sponsors counts in. */
const SPONSORS = 'https://github.com/sponsors/meetbalance-app?frequency=one-time';
const AMOUNTS = [10, 25, 50];

/** Where each group of `tiles` begins; the names of the groups are `tileGroups`. */
const GROUPS = [0, 6, 14, 26];

export function Features({ t }: { t: Copy }) {
  return (
    <section className="features" id="features" data-scene="rest">
      <div className="wrap">
        <div className="section-top">
          <Head a={t.everything.head} b={t.everything.headItalic} />
          <p className="lead">{t.everything.sub}</p>
        </div>
        <div className="feature-cols">
          {GROUPS.map((from, i) => (
            <div key={from}>
              <h3>{t.tileGroups[i]}</h3>
              {t.tiles.slice(from, GROUPS[i + 1]).map((tile) => (
                <details key={tile.name}><summary>{tile.name}</summary><p>{tile.body}</p></details>
              ))}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

/** Who makes it, what they earn from it, and where to find them. */
export function Maker({ s }: { s: Story }) {
  const m = s.maker;
  return (
    <section className="maker" id="maker">
      <div className="wrap faq-in">
        <Head a={m.head} b={m.italic} />
        <div>
          <p className="lead">{m.why}</p>
          <p className="lead">{m.money}</p>
          <p className="lead">{m.reach} <a className="textlink" href={`mailto:${ADDRESS}`}>{ADDRESS}</a>, <a className="textlink" href={`${REPO}/issues`} target="_blank" rel="noopener noreferrer">{m.code}</a>.</p>
        </div>
      </div>
    </section>
  );
}

export function Faq({ s }: { s: Story }) {
  return (
    <section className="faq" id="faq">
      <div className="wrap faq-in">
        <Head a={s.faq.head} b={s.faq.italic} />
        <div>{s.faq.items.map((item) => <details key={item.q}><summary>{item.q}</summary><p>{item.a}{item.card && <> <button type="button" className="textlink" popoverTarget={item.card}>{item.card === 'support' ? s.support.head : s.finder.open}</button></>}</p></details>)}</div>
      </div>
      <div className="note" id="support" popover="auto" role="dialog" aria-labelledby="support-head" data-lenis-prevent="">
        <p className="note-head" id="support-head">{s.support.head}</p>
        <p>{s.support.body}</p>
        <p>{s.support.honest}</p>
        <p className="pick">{s.support.pick}</p>
        <p className="pills">{AMOUNTS.map((n) => <a key={n} className="pill" href={`${SPONSORS}&amount=${n}`} target="_blank" rel="noopener noreferrer">{fill(s.support.amount, { n })}</a>)}</p>
        <p><a className="textlink" href={SPONSORS} target="_blank" rel="noopener noreferrer">{s.support.other}</a></p>
        <button type="button" className="textlink" popoverTarget="support" popoverTargetAction="hide">{s.cloud.close}</button>
      </div>
    </section>
  );
}

/** The two discs of the logo, the last words on the larger one, and the foot of the page. */
export function Closing({ s, t, locale }: { s: Story; t: Copy; locale: Locale }) {
  return (
    <section className="closing" data-scene="logo">
      <div className="closing-in" data-pin="">
        <div className="hung"><div className="closing-words" data-disc="1"><Head a={t.cta.head} b={t.cta.headItalic} /></div></div>
        <Install c={t.cards} />
        <p className="closing-links"><a className="textlink" href="#cloud">{s.hero.cloud}</a><button type="button" className="textlink" popoverTarget="support">{s.support.head}</button></p>
        <footer>
          <Lockup size={21} stroke="currentColor" color="currentColor" />
          <span>{t.footerLegal}</span>
          {PRIVACY_ENABLED && <a href={PRIVACY_URLS[locale]}>{t.legal.privacy}</a>}
          {CLOUD_LEGAL_ENABLED && <><a href={TERMS_URLS[locale]}>{t.legal.terms}</a><a href={IMPRESSUM_URLS[locale]}>{t.legal.impressum}</a></>}
          <a href="#features">{t.nav.features}</a>
          <a href={REPO} target="_blank" rel="noopener noreferrer">GitHub</a>
          <span className="foot-langs">{(Object.keys(LOCALE_LABEL) as Locale[]).map((l) => <a key={l} href={HOME_URLS[l]} hrefLang={l} aria-current={l === locale ? 'page' : undefined} onClick={() => rememberLocale(l)}>{LOCALE_LABEL[l]}</a>)}</span>
        </footer>
      </div>
    </section>
  );
}
