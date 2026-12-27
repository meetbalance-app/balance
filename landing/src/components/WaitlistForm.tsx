import { useState, type FormEvent } from 'react';
import { API_BASE, PRIVACY_ENABLED } from '../config';
import type { Copy, Locale } from '../copy';
import { INK, MUTED, SAGE, BG, SURFACE, BORDER, CLAY, SOFT } from '../theme';
import { PRIVACY_URLS } from '../urls';

type WaitlistCopy = Copy['waitlist'];
type Status = 'idle' | 'submitting' | 'success' | 'invalid' | 'rate' | 'mail' | 'error';

/* Public waitlist signup form. Posts to the backend on the landing's own origin
   (relative /api/v1/waitlist/signups) — no third-party form service, no CORS. A signup waits for
   the click in its confirmation mail (#2080), so success says to look in the mail; the mail and the
   pages it opens speak the page's language. The response is membership-blind: an identical 202
   whether the email is new or already present (429 = rate-limited, 422 = invalid, 503/502 = the
   confirmation mail could not go, and nothing was stored).
   THE LINE UNDER IT LINKS TO THE PRIVACY PAGE (#487, acceptance 4), in the reader's language: a
   form that takes an address names the statement that says what happens to it. The waitlist goes
   on only after that page (vite.config.ts refuses WAITLIST_ENABLED without PRIVACY_ENABLED), and
   the link waits for the same switch, so it never points at a page that is not built. */
export function WaitlistForm({ t, privacyLabel, locale }: { t: WaitlistCopy; privacyLabel: string; locale: Locale }) {
  const [email, setEmail] = useState('');
  /* HONEYPOT (#129). A reader never sees this field and never fills it; a bot walking the form
     fills every input it finds. The backend discards a request that carries a value and answers
     exactly as it answers a clean one, so the trap teaches nothing. */
  const [company, setCompany] = useState('');
  const [status, setStatus] = useState<Status>('idle');

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (status === 'submitting') return;
    setStatus('submitting');
    try {
      const res = await fetch(`${API_BASE}/api/v1/waitlist/signups`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), locale, company }),
      });
      if (res.status === 429) return setStatus('rate');
      if (res.status === 422) return setStatus('invalid');
      if (res.status === 502 || res.status === 503) return setStatus('mail');
      return setStatus(res.ok ? 'success' : 'error');
    } catch {
      setStatus('error');
    }
  };

  if (status === 'success') {
    return (
      <div
        role="status"
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 10, margin: '0 auto',
          background: SOFT, color: INK, borderRadius: 999, padding: '15px 26px',
          fontSize: 16, fontWeight: 600,
        }}
      >
        <span style={{ color: SAGE, fontWeight: 700 }}>✓</span>
        {t.success}
      </div>
    );
  }

  const inlineError =
    status === 'invalid' ? t.invalid
    : status === 'rate' ? t.rateLimit
    : status === 'mail' ? t.mailUnavailable
    : status === 'error' ? t.error
    : '';

  return (
    <form onSubmit={submit} noValidate style={{ maxWidth: 470, margin: '0 auto' }}>
      {/* OUT OF SIGHT AND OUT OF THE TAB ORDER, and hidden from assistive technology too: a
          screen-reader user is a reader, and a label they can hear is a field they can fill.
          `display: none` is avoided on purpose — the crudest bots skip what is not laid out, and
          those are the ones this catches. */}
      <div aria-hidden="true" style={{ position: 'absolute', left: -9999, width: 1, height: 1, overflow: 'hidden' }}>
        <label htmlFor="wl-company">Company</label>
        <input
          id="wl-company"
          name="company"
          type="text"
          tabIndex={-1}
          autoComplete="off"
          value={company}
          onChange={(e) => setCompany(e.target.value)}
        />
      </div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'stretch', flexWrap: 'wrap', justifyContent: 'center' }}>
        <input
          type="email"
          required
          value={email}
          onChange={(e) => { setEmail(e.target.value); if (status !== 'idle' && status !== 'submitting') setStatus('idle'); }}
          placeholder={t.placeholder}
          aria-label={t.placeholder}
          autoComplete="email"
          style={{
            flex: '1 1 220px', minWidth: 0, background: SURFACE, border: `1px solid ${BORDER}`,
            borderRadius: 999, padding: '15px 22px', fontSize: 16, color: INK,
            fontFamily: 'inherit', outline: 'none',
          }}
        />
        <button
          type="submit"
          className="btn"
          disabled={status === 'submitting'}
          style={{
            flexShrink: 0, background: SAGE, color: BG, border: 'none', borderRadius: 999,
            padding: '15px 26px', fontSize: 16, fontWeight: 600, cursor: 'pointer',
            boxShadow: '0 6px 20px rgba(111,127,110,.28)', opacity: status === 'submitting' ? 0.7 : 1,
          }}
        >
          {status === 'submitting' ? t.submitting : t.button}
        </button>
      </div>
      {inlineError && (
        <div role="alert" style={{ fontSize: 14, color: CLAY, marginTop: 12 }}>{inlineError}</div>
      )}
      <p style={{ fontSize: 13, color: MUTED, margin: '14px 0 0' }}>
        {t.privacy}
        {PRIVACY_ENABLED && <>{' · '}<a className="lnk" href={PRIVACY_URLS[locale]}>{privacyLabel}</a></>}
      </p>
    </form>
  );
}
