import { useState } from 'react';
import { BANK_LIST, CHECKED, SIMPLEFIN, findBanks, otherKind } from '../banks';
import type { Locale } from '../copy';
import type { Story } from '../story';
import { INTL, fill } from './money';

/** "Does it work with my bank?", answered while the reader types. Nothing typed leaves the page. */
export function BankFinder({ s, locale }: { s: Story; locale: Locale }) {
  const [typed, setTyped] = useState('');
  const f = s.finder;
  const found = findBanks(typed);
  const other = otherKind(typed);
  const countries = new Intl.DisplayNames(INTL[locale], { type: 'region' });
  const day = new Intl.DateTimeFormat(INTL[locale], { dateStyle: 'long', timeZone: 'UTC' }).format(new Date(CHECKED));
  return (
    <div className="note" id="find-bank" popover="auto" role="dialog" aria-labelledby="find-bank-head" data-lenis-prevent="">
      <p className="note-head" id="find-bank-head">{f.head}</p>
      <div className="join finder">
        <label htmlFor="find-bank-name">{f.label}</label>
        <div><input id="find-bank-name" type="text" enterKeyHint="search" autoComplete="off" spellCheck={false} placeholder={f.placeholder} value={typed} onChange={(e) => setTyped(e.target.value)} /></div>
        <div className="finder-said" role="status">
          {other && <p>{f.other}</p>}
          {!found ? !other && <p>{f.hint}</p>
            : found.length ? <><p className="finder-yes">{other ? f.personal : f.yes}</p><ul>{found.map((b) => <li key={b.name}><b>{b.name}</b> <span>{b.countries.map((c) => countries.of(c)).join(', ')}</span></li>)}</ul></>
            : <p>{f.no}</p>}
        </div>
      </div>
      <p className="finder-more"><a className="textlink" href={BANK_LIST} target="_blank" rel="noopener noreferrer">{f.all}</a><a className="textlink" href={SIMPLEFIN} target="_blank" rel="noopener noreferrer">{f.us}</a></p>
      <p className="finder-small">{fill(f.checked, { day })}</p>
      <button type="button" className="textlink" popoverTarget="find-bank" popoverTargetAction="hide">{s.cloud.close}</button>
    </div>
  );
}
