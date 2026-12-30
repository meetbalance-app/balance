import { useState } from 'react';
import type { Copy } from '../copy';

const COMMAND = 'wget -qO- https://meetbalance.app/install.sh | bash';
/** Where a narrow box may break it: after the address. */
const FILE = COMMAND.indexOf('install.sh');

function copyText(text: string) {
  const byHand = () => {
    const area = document.createElement('textarea');
    area.value = text;
    area.style.cssText = 'position:fixed;opacity:0';
    document.body.append(area);
    area.select();
    try { document.execCommand('copy'); } catch { /* the reader can still select the line */ }
    area.remove();
  };
  if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).catch(byHand);
  else byHand();
}

/** The one line that installs Balance, with a button that copies it. */
export function Install({ c, id }: { c: Copy['cards']; id?: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="install" id={id}>
      <span aria-hidden="true">$</span>
      <code>{COMMAND.slice(0, FILE)}<wbr />{COMMAND.slice(FILE)}</code>
      <button type="button" className="copybtn" aria-label={c.copyCommand} onClick={() => { copyText(COMMAND); setDone(true); window.setTimeout(() => setDone(false), 1600); }}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          {done ? <path d="M20 6L9 17l-5-5" /> : <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V5a2 2 0 0 1 2-2h10" /></>}
        </svg>
      </button>
    </div>
  );
}
