import { useRef, useState, type CSSProperties } from 'react';
import type { Copy, Locale } from '../copy';
import { WAITLIST_ENABLED } from '../config';
import { WaitlistForm } from '../components/WaitlistForm';
import { CURRENCIES, cloudPrices, currencyForPage, symbolOf, type Currency } from '../prices';
import type { Story } from '../story';
import { demoUrl } from '../urls';
import { Install } from './Install';
import { INTL, fill, type Money } from './money';
import { clamp } from './scroll';
import { FREE, TODAY } from './example';
import { BankFinder } from './BankFinder';
import { Head } from './Head';

export const REPO = 'https://github.com/meetbalance-app/balance';

/** The app itself, hung on the wall: by day and by night, with a line between them to drag. */
export function Show({ s, t, locale }: { s: Story; t: Copy; locale: Locale }) {
  const [at, setAt] = useState(50);
  const box = useRef<HTMLDivElement>(null);
  const move = (e: React.PointerEvent) => {
    if (e.pointerType !== 'mouse' && e.buttons === 0) return;
    const b = box.current!.getBoundingClientRect();
    setAt(clamp(((e.clientX - b.left) / b.width) * 100, 0, 100));
  };
  return (
    <section className="act act-show" data-scene="app">
      <div className="act-pin" data-pin="">
        <div className="act-words"><Head a={s.show.head} b={s.show.italic} breaks /><p className="lead">{s.show.body}</p><p className="show-demo"><a className="textlink" href={demoUrl(locale)}>{s.show.demo}</a></p></div>
        <div className="show-hook"><div className="show-frame" ref={box} style={{ '--at': `${at}%` } as CSSProperties} onPointerMove={move} onPointerDown={move}>
          <img src={`/screenshots/app-${locale}-light.webp`} alt={t.board.alt} width={1440} height={900} loading="lazy" draggable={false} />
          <img className="show-night" src={`/screenshots/app-${locale}-dark.webp`} alt="" width={1440} height={900} loading="lazy" draggable={false} />
          <i className="show-line" aria-hidden="true" />
          <input type="range" min={0} max={100} value={Math.round(at)} aria-label={s.show.slider} onChange={(e) => setAt(Number(e.target.value))} />
        </div></div>
      </div>
    </section>
  );
}

/** What it keeps from an answer: asked once, known from then on. */
export function Learn({ s }: { s: Story }) {
  const l = s.learn;
  const discs = [[1, l.asks, l.once], [0, l.knows, l.next], [2, l.knows, l.always]] as const;
  return (
    <section className="act act-learn" data-scene="learn">
      <div className="act-pin" data-pin="">
        <div className="act-words"><Head a={l.head} b={l.italic} breaks /><p className="lead">{l.body}</p></div>
        <div className="hung">
          {discs.map(([i, name]) => <b className={`face face-learn ${i === 1 ? '' : 'is-light'}`} key={i} data-disc={i}>{name}</b>)}
          {discs.map(([i, , when]) => <p className="caption" key={i} data-disc={i} data-place="fixed">{when}</p>)}
        </div>
      </div>
    </section>
  );
}

/** Which banks it reads: the largest way in on the disc, the others in words. */
export function Banks({ s, locale }: { s: Story; locale: Locale }) {
  const b = s.banks;
  return (
    <section className="act act-banks" id="bank" data-scene="banks">
      <div className="act-pin" data-pin="">
        <div className="act-words"><Head a={b.head} /><p className="lead">{b.body}</p><p className="lead">{b.also}</p><p className="show-demo"><button type="button" className="note-open" popoverTarget="find-bank">{s.finder.open}</button></p></div>
        <div className="hung"><b className="face face-bank is-light" data-disc="1">{b.big}</b><p className="caption" data-disc="1" data-place="fixed">{b.what}</p></div>
      </div>
      <BankFinder s={s} locale={locale} />
    </section>
  );
}

/** Who can see what: you are inside, and nobody else is. */
export function Trust({ s, t }: { s: Story; t: Copy }) {
  const w = s.trust;
  return (
    <section className="act act-rings" data-scene="rings">
      <div className="act-pin" data-pin="">
        <div className="act-words">
          <Head a={w.head} b={w.italic} />
          <p className="lead">{w.body}</p>
          <ul className="facts">{t.openSource.facts.map((f) => <li key={f}>{f}</li>)}</ul>
          <a className="textlink" href={REPO} target="_blank" rel="noopener noreferrer">{t.openSource.link}</a>
        </div>
        <div className="hung" aria-hidden="true"><b className="face face-you" data-disc="1">{w.you}</b></div>
      </div>
    </section>
  );
}

/** One line, the wire itself, and a disc that rolls along it. */
export function Self({ s, t }: { s: Story; t: Copy }) {
  return (
    <section className="act act-line" id="ways" data-scene="line">
      <span className="anchor" id="install" />
      <div className="act-pin" data-pin="">
        <Head a={s.self.head} b={s.self.italic} breaks />
        <div className="line-under">
          <Install c={t.cards} />
          <p className="lead">{s.self.body}</p>
          <p className="small">{s.self.needs} <a className="textlink" href={`${REPO}/blob/main/docs/self-hosting/install.md`} target="_blank" rel="noopener noreferrer">{s.self.guide}</a></p>
        </div>
      </div>
    </section>
  );
}

/** The version we will run for you: the cloud, and who carries what. */
export function Cloud({ s, t, money, label }: { s: Story; t: Copy; money: Money; label: string }) {
  const perDay = fill(s.number.perDay, { amount: money.whole(Math.floor(FREE / (money.days - TODAY))), date: money.date(money.days) }).replace(/\.{2}/g, '.');
  return (
    <>
      <section className="act act-cloud" id="cloud" data-scene="cloud">
        <div className="act-pin" data-pin="">
          <div className="act-words">
            <p className="tag">{t.pricing.cloudName}</p>
            <Head a={s.cloud.head} b={s.cloud.italic} breaks />
            <p className="lead">{s.cloud.body}</p>
            <p className="when">{t.pricing.cloudNotOpen}</p>
          </div>
          <div className="hung" aria-hidden="true"><p className="face face-dial" data-disc="1"><span>{label}</span><b>{money.whole(FREE)}</b><span>{perDay}</span></p></div>
        </div>
      </section>
      <section className="act act-lift" data-scene="lift">
        <div className="act-pin" data-pin="">
          <div className="act-words">
            <Head a={s.lift.head} b={s.lift.italic} breaks />
            <p className="lead">{s.lift.body}</p>
          </div>
          <div className="hung">
            <ul className="face face-parts" data-disc="1">{s.lift.parts.map((p) => <li key={p}>{p}</li>)}</ul>
            <b className="face face-you" data-disc="2">{s.trust.you}</b>
          </div>
        </div>
      </section>
    </>
  );
}

/** Yours or ours: the same weight on both sides. */
export function Choice({ s, t, locale }: { s: Story; t: Copy; locale: Locale }) {
  const [currency, setCurrency] = useState<Currency>(currencyForPage(locale));
  const price = cloudPrices(currency);
  const written = (text: string) => (locale === 'en' ? text : text.replace(/^(\S)([\d.]+)$/, (_, sign: string, n: string) => {
    const figure = Number(n).toLocaleString(INTL[locale], { minimumFractionDigits: n.includes('.') ? 2 : 0 });
    return locale === 'de' ? `${figure}\u00a0${sign}` : `${sign}${figure}`;
  }));
  const vars = { year: written(price.year), month: written(price.month) };
  const c = s.choice;
  return (
    <section className="act act-choice" data-scene="choice">
      <div className="act-pin" data-pin="">
        <div className="hung">
          <p className="face face-choice is-light" data-disc="0"><b>{c.self}</b><span>{t.pricing.selfPrice}</span></p>
          <ul className="caption" data-disc="0" data-place="fixed"><li>{c.selfDoes}</li><li><a className="textlink" href="#install">{s.hero.install}</a></li></ul>
          <p className="face face-choice" data-disc="1"><b>{c.cloud}</b><span>{fill(s.cloud.price, vars)}</span></p>
          <ul className="caption" data-disc="1" data-place="fixed"><li>{c.cloudDoes}</li>{WAITLIST_ENABLED && <li><button type="button" className="textlink" popoverTarget="waitlist">{t.waitlist.button}</button></li>}</ul>
        </div>
        <div className="choice-foot">
          <Head a={s.compare.head} b={s.compare.italic} />
          <p className="small">
            {t.pricing.cloudNotOpen}. {fill(s.cloud.price, vars)} {fill(s.cloud.monthly, vars)}.
            {t.pricing.currency && (
              <span className="currency" role="group" aria-label={t.pricing.currency.label}>
                {CURRENCIES.map((x) => <button key={x} type="button" aria-pressed={x === currency} onClick={() => setCurrency(x)}>{symbolOf(x)}</button>)}
              </span>
            )}
          </p>
          <button type="button" className="small note-open" popoverTarget="cloud-note">{s.cloud.honest}</button>
          {/* A popover, because the discs and their links hang in front of anything in the page itself. */}
          <div className="note" id="cloud-note" popover="auto" role="dialog" aria-labelledby="cloud-note-head" data-lenis-prevent="">
            <p className="note-head" id="cloud-note-head">{s.cloud.honest}</p>
            <p>{t.pricing.privacyCloudMore}</p>
            <button type="button" className="textlink" popoverTarget="cloud-note" popoverTargetAction="hide">{s.cloud.close}</button>
          </div>
          {WAITLIST_ENABLED && (
            <div className="note" id="waitlist" popover="auto" role="dialog" aria-labelledby="waitlist-head" data-lenis-prevent="">
              <p className="note-head" id="waitlist-head">{t.waitlist.button}</p>
              <p>{t.waitlist.sub}</p>
              <WaitlistForm t={t.waitlist} privacyLabel={t.legal.privacy} locale={locale} />
              <button type="button" className="textlink" popoverTarget="waitlist" popoverTargetAction="hide">{s.cloud.close}</button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
