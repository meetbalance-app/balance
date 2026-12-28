import { useState, type ReactNode } from 'react';
import { Lockup } from './Brand';
import { COPY, type Copy, type Locale, type UntangleCopy } from './copy';
import { Mobile } from './mobile/Mobile';
import { billsOf, discOf, type SceneName } from './mobile/scenes';
import { Closing, Faq, Features } from './page/End';
import { FREE, TODAY, monthOf } from './page/example';
import { Head } from './page/Head';
import { Cue, Header } from './page/Header';
import { Install } from './page/Install';
import { moneyFor, type Money } from './page/money';
import { Rooms } from './page/Rooms';
import { Spend } from './page/Spend';
import { Banks, Choice, Cloud, Learn, REPO, Self, Show, Trust } from './page/Ways';
import { STORY } from './story';
import { demoUrl } from './urls';

/** The tile that carries the app's own name for the free amount. */
const SAFE = 16;

/** The share card, 1200 by 630, photographed per language by scripts/gen-og-image.mjs (`?og`). */
export function OgCard({ copy, locale }: { copy: Copy; locale: Locale }) {
  const [money] = useState(() => moneyFor(locale));
  return (
    <div className="og-card" data-scene="card">
      <Mobile u={copy.untangle} money={money} today="" />
      <div className="og-words">
        <Lockup size={40} stroke="currentColor" color="currentColor" />
        <h1 className="head">{copy.og.head1}<br />{copy.og.headItalic}</h1>
      </div>
      <div className="hung"><p className="face" data-disc="0"><span>{copy.tiles[SAFE].name}</span><b>{money.whole(FREE)}</b></p></div>
    </div>
  );
}

/** A part of the story: the mobile hangs in `scene`, and a few words stand beside it. */
function Act({ scene, head, body, id, children }: { scene: SceneName; head: string; body?: string; id?: string; children?: ReactNode }) {
  return (
    <section className={`act act-${scene}`} id={id} data-scene={scene}>
      <div className="act-pin" data-pin="">
        <div className="act-words"><Head a={head} />{body && <p className="lead">{body}</p>}</div>
        {children}
      </div>
    </section>
  );
}

/** Every bill of the month, at its own bead on the wire. */
function Bills({ u, money }: { u: UntangleCopy; money: Money }) {
  return (
    <ul className="hung">
      {billsOf(u).map((b, i) => (
        <li key={b.cat} className="bill" data-disc={discOf(i)}><span>{money.date(b.day)}</span><b>{b.cat}</b><span>{money.whole(b.amount)}</span></li>
      ))}
    </ul>
  );
}

export default function App({ locale }: { locale: Locale }) {
  const t = COPY[locale];
  const s = STORY[locale];
  const [money] = useState(() => moneyFor(locale));
  const [rent] = billsOf(t.untangle);
  return (
    <>
      <Mobile u={t.untangle} money={money} today={s.month.today} />
      <Header s={s} locale={locale} />
      <Cue s={s} />
      <main id="top">
        <section className="act act-hero" data-scene="hero">
          <div className="act-pin" data-pin="">
            <div className="act-words">
              <Head as="h1" a={t.hero.head1} b={t.hero.headItalic} breaks />
              <p className="lead">{t.hero.sub}</p>
              <Install c={t.cards} />
              <p className="hero-links">
                <a className="textlink" href={demoUrl(locale)}>{s.hero.demo}</a>
                <a className="textlink" href="#cloud">{s.hero.cloud}</a>
                <a className="textlink" href={REPO} target="_blank" rel="noopener noreferrer">{s.hero.code}</a>
              </p>
            </div>
          </div>
        </section>
        <Act scene="bank" {...s.statement.from}>
          <p className="hung"><span className="face face-code" data-disc="0">{rent.text.replace(/\s+/g, ' ').toUpperCase().slice(0, 34)}</span></p>
        </Act>
        <Act scene="named" {...s.acts.named}>
          <p className="hung"><span className="face face-name is-light" data-disc="0"><b>{rent.cat}</b><i>{money.whole(rent.amount)}</i></span></p>
        </Act>
        <Show s={s} t={t} locale={locale} />
        <Act scene="month" id="month" head={s.acts.month.head} body={s.acts.month.body}>
          <Bills u={t.untangle} money={money} />
          <div className="hung"><p className="cursor" data-cursor=""><span>{money.date(TODAY)}, {s.month.today}</span><b>{money.whole(monthOf(t.untangle, money.days)[TODAY - 1].balance)}</b></p></div>
        </Act>
        <Spend u={t.untangle} s={s} money={money} label={t.hero.freeLabel.replace('{month}', money.month)} />
        <Learn s={s} />
        <Rooms s={s} />
        <Banks s={s} />
        <Trust s={s} t={t} />
        <Self s={s} t={t} />
        <Cloud s={s} t={t} money={money} label={t.hero.freeLabel.replace('{month}', money.month)} />
        <Choice s={s} t={t} locale={locale} />
        <Features t={t} />
        <Faq s={s} />
        <Closing s={s} t={t} locale={locale} />
      </main>
    </>
  );
}
