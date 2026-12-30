import { useEffect, useRef, useState, type ReactNode } from 'react';
import { roomAt } from '../mobile/scenes';
import type { Story } from '../story';
import { Head } from './Head';
import { isStill, isTall, onScroll } from './scroll';

/* What the app does for you, one thing at a time: the disc turns over for the next one. */

const SIGNS: ReactNode[] = [
  <path key="0" d="M4 7h16M4 12h11M4 17h6" />,
  <path key="1" d="M20 12a8 8 0 1 1-2.6-5.9M20 3.5V8h-4.500" />,
  <path key="2" d="M4 17l5-5 4 3 7-8" />,
  <path key="3" d="M8.500 9a3.500 3.500 0 1 1 5.200 3.100c-1.200.700-1.700 1.300-1.700 2.700M12 18.500v.1" />,
  <path key="4" d="M5 9.500h14M5 14.500h14" />,
  <circle key="5" cx="12" cy="12" r="1" />,
];

export function Rooms({ s }: { s: Story }) {
  const t = s.rooms;
  const list = [t.envelopes, t.subs, t.worth, t.ask, t.normal, t.zen];
  const ref = useRef<HTMLElement>(null);
  const [at, setAt] = useState(0);
  // Without motion nothing turns, and all six are told at once where they fit: a tall window tells them one by one.
  const [all] = useState(() => isStill() && !isTall());
  useEffect(() => {
    if (all) return;
    return onScroll(() => {
      if (!ref.current) return;
      const { top, height } = ref.current.getBoundingClientRect();
      setAt(roomAt(-top / Math.max(1, height - window.innerHeight)).index);
    });
  }, [all]);
  return (
    <section className={`act act-rooms ${all ? 'is-all' : ''}`} id="rooms" data-scene="rooms" ref={ref}>
      <div className="act-pin" data-pin="">
        <div className="hung" aria-hidden="true"><svg className="sign" data-disc="1" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth=".7" strokeLinecap="round" strokeLinejoin="round">{SIGNS[at]}</svg></div>
        <div className="act-words">
          <Head a={t.head} b={t.italic} />
          <ul className="rooms-list">
            {list.map((r, i) => <li key={r.head} className={i === at ? 'is-now' : ''}><h3>{r.head}</h3><div><p>{r.body}</p></div></li>)}
          </ul>
        </div>
      </div>
    </section>
  );
}
