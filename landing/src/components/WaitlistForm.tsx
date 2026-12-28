import { useState, type FormEvent } from 'react';

import { PRIVACY_ENABLED } from '../config';
import type { Copy, Locale } from '../copy';
import { fill } from '../page/money';
import { PRIVACY_URLS } from '../urls';

export const ADDRESS = 'info@meetbalance.app';

/* THE FORM SENDS NOTHING ITSELF. GitHub Pages serves this site and cannot receive a form, so the
   button opens the reader's own mail program with the message written, and the reader sends it: no
   form service sees the address, and the list is the mailbox it arrives in. A page cannot tell
   whether a mail program opened, so the address stands below for whoever sees nothing happen.
   `method` and `action` are for a page without JavaScript: a plain form would put what was typed in
   the page's own address.
   THE LAST LINE LINKS TO THE PRIVACY PAGE (#487, acceptance 4), in the reader's language, and the
   waitlist goes on only while that page is built (vite.config.ts). */
export function WaitlistForm({ t, privacyLabel, locale }: { t: Copy['waitlist']; privacyLabel: string; locale: Locale }) {
  const [said, setSaid] = useState<'opened' | 'invalid' | null>(null);
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const field = e.currentTarget.elements.namedItem('email') as HTMLInputElement;
    if (!field.value.trim() || !field.validity.valid) { setSaid('invalid'); field.focus(); return; }
    const body = fill(t.message, { email: field.value.trim() }).replace(/\n/g, '\r\n');
    window.location.href = `mailto:${ADDRESS}?subject=${encodeURIComponent(t.subject)}&body=${encodeURIComponent(body)}`;
    setSaid('opened');
  };
  return (
    <form className="join" onSubmit={submit} onChange={() => setSaid(null)} noValidate method="post" encType="text/plain" action={`mailto:${ADDRESS}?subject=${encodeURIComponent(t.subject)}`}>
      <label htmlFor="join-email">{t.label}</label>
      <div>
        <input id="join-email" name="email" type="email" required autoComplete="email" placeholder={t.placeholder} aria-invalid={said === 'invalid'} aria-describedby="join-said" />
        <button type="submit">{t.send}</button>
      </div>
      <p id="join-said" role="status">{said === 'opened' ? t.opened : said === 'invalid' ? t.invalid : t.how}</p>
      <p>{t.byHand} <a className="textlink" href={`mailto:${ADDRESS}`}>{ADDRESS}</a>.</p>
      <p>{t.privacy}{PRIVACY_ENABLED && <> <a className="textlink" href={PRIVACY_URLS[locale]}>{privacyLabel}</a></>}</p>
    </form>
  );
}
