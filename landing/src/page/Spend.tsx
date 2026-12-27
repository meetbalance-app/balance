import { useEffect, useRef, useState } from 'react';
import type { UntangleCopy } from '../copy';
import { setBuy } from '../mobile/Mobile';
import type { Story } from '../story';
import { FREE, TODAY, bufferOf } from './example';
import { fill, type Money } from './money';
import { Head } from './Head';
import { isStill, onScroll } from './scroll';

/* THE NUMBER, AND WHAT IT HAS TO CARRY. What the reader picks goes up to the other end of the beam
   (`Mobile`), and the beam goes down by what it costs. Halfway through the part it picks the laptop
   by itself, until the reader picks something. */

const PRICES = [4.5, 64, 420, 1250, 1990];
const LAPTOP = 3;

export function Spend({ u, s, money, label }: { u: UntangleCopy; s: Story; money: Money; label: string }) {
  const t = s.number;
  const [pick, setPick] = useState(-1);
  const own = useRef(false);
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (isStill()) return;
    return onScroll(() => {
      if (own.current || !ref.current) return;
      const { top, height } = ref.current.getBoundingClientRect();
      setPick(-top / Math.max(1, height - window.innerHeight) > 0.42 ? LAPTOP : -1);
    });
  }, []);
  useEffect(() => setBuy(pick, PRICES[pick] ?? 0), [pick]);
  const left = FREE - (PRICES[pick] ?? 0);
  const bills = u.upcoming.reduce((sum, b) => sum + b.amount, 0);
  const lines: [string, string][] = [
    [u.buffer, money.whole(bufferOf(u))],
    [u.bills, money.whole(-bills)],
    [u.cards, money.whole(-u.cardsDue)],
  ];
  const price = (i: number) => (Number.isInteger(PRICES[i]) ? money.whole(PRICES[i]) : money.cents(PRICES[i]));
  return (
    <section className="act act-number" id="number" data-scene="number" ref={ref}>
      <div className="act-pin" data-pin="">
        <p className="number-plain">{money.whole(left)}</p>
        <div className="hung" aria-hidden="true">
          {t.items.map((name, i) => <p className={`face face-buy ${i > 2 ? 'is-light' : ''}`} key={name} data-disc={3 + i}><b>{name}</b><span>{price(i)}</span></p>)}
        </div>
        <p className={`number-verdict ${left < 0 ? 'is-over' : ''}`} role="status">
          <span className="hidden-words">{money.whole(left)}. </span>
          {pick < 0 ? label : left < 0
            ? fill(t.over, { amount: money.whole(Math.abs(Math.round(left))) })
            : fill(t.perDay, { amount: money.whole(Math.floor(left / (money.days - TODAY))), date: money.date(money.days) }).replace(/\.{2}/g, '.')}
        </p>
        <div className="number-foot">
          <Head a={t.head} b={t.italic} />
          <div className="shop">
            {t.items.map((name, i) => (
              <button key={name} type="button" className="buy" aria-pressed={pick === i} onClick={() => { own.current = true; setPick(pick === i ? -1 : i); }}>
                <span data-word={i}>{name}</span><span className="hidden-words">, {price(i)}</span>
              </button>
            ))}
          </div>
          <dl className="hidden-words">{lines.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        </div>
      </div>
    </section>
  );
}
