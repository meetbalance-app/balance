/* The banks the finder on the page knows by name. READ BY HAND, not copied by a program: Enable
   Banking keeps the full list (its address is `BANK_LIST`) and its terms forbid collecting it
   automatically. Each name below was looked up there on the day in `CHECKED`, with "Personal" as the
   use, and stood under that country with account information in production.

   It is short on purpose: the names people type most in the countries this page is written for. A
   bank that is not here may well work, and the finder says so. Change a name only after looking it
   up again, and move `CHECKED` with it. The names belong to the banks. */

export const BANK_LIST = 'https://enablebanking.com/open-banking-apis/';
export const SIMPLEFIN = 'https://beta-bridge.simplefin.org/';
export const CHECKED = '2026-12-28';

/** Under each country's code (`Intl.DisplayNames` writes its name). A bar holds other spellings. */
const BANKS: Record<string, string[]> = {
  NL: ['ABN AMRO', 'ASN Bank', 'bunq', 'ING', 'Knab', 'N26', 'NN Bank|Nationale-Nederlanden', 'PayPal', 'Rabobank', 'RegioBank|Regio Bank', 'Revolut', 'SNS|SNS Bank', 'Triodos Bank', 'Van Lanschot', 'Wise'],
  BE: ['Argenta', 'Belfius', 'Beobank', 'BNP Paribas Fortis', 'bunq', 'CBC', 'Crelan', 'Deutsche Bank', 'Europabank', 'Fintro', 'Hello bank!', 'ING', 'KBC', 'Keytrade Bank', 'N26', 'Nagelmackers', 'PayPal', 'Revolut', 'Triodos Bank', 'Van Breda', 'vdk bank', 'Wise'],
  DE: ['apoBank', 'bunq', 'C24', 'Commerzbank', 'Consorsbank', 'Deutsche Bank', 'DKB|Deutsche Kreditbank', 'GLS Bank', 'HypoVereinsbank|HVB UniCredit', 'ING', 'N26', 'norisbank', 'Postbank', 'Raiffeisenbank', 'Revolut', 'Santander', 'Sparda-Bank', 'Sparkasse', 'TARGOBANK', 'Volksbank'],
  AT: ['Addiko Bank', 'Anadi Bank', 'Bank Austria|UniCredit', 'bank99', 'BAWAG', 'BKS Bank', 'BTV', 'bunq', 'Erste Bank|Sparkasse', 'Hypo Tirol', 'Hypo Vorarlberg', 'N26', 'Oberbank', 'PayPal', 'Raiffeisen', 'Revolut', 'Volksbank'],
  IE: ['AIB|Allied Irish Banks', 'An Post Money', 'Bank of Ireland', 'bunq', 'EBS', 'N26', 'PayPal', 'PTSB|Permanent TSB', 'Revolut', 'Wise'],
  GB: ['Barclays', 'Coutts', 'HSBC', 'NatWest', 'RBS|Royal Bank of Scotland', 'Ulster Bank'],
};

const plain = (s: string) => s.normalize('NFD').replace(/[^\p{L}\p{N}]/gu, '').toLowerCase();

/* A kind of account nobody looked up: business, savings, a credit card. "Sparkasse" and "Sparda" are
   banks, and "Crédit" begins a few, so these are whole words. */
const word = (list: string) => new RegExp(`(?<!\\p{L})(${list})(?!\\p{L})`, 'giu');
const OTHER_KIND = word('zakelijke?|zakenrekening(en)?|bedrijfsrekening(en)?|business|corporate|commercial|gesch(ä|ae)ft(lich)?|(gesch(ä|ae)fts?|firmen)-?(kunden?)?-?(kont(o|en))?|spaarrekening(en)?|sparen|savings?|spar(kont(o|en)|buch)|(tages|fest)geld(konto)?|credit ?-?(cards?|kaart(en)?)|kreditkarten?');
const ACCOUNT = word('rekening(en)?|accounts?|kont(o|en)');

/** Does this ask about a kind of account the list says nothing of? */
export const otherKind = (typed: string) => typed.normalize('NFC').search(OTHER_KIND) >= 0;

/** The banks whose name holds what was typed, those that begin with it first, and a bank whose whole
    name the typed words begin with ("ING Bank", "Sparkasse Köln"). Null while there is too little to
    look for. */
export function findBanks(asked: string): { name: string; countries: string[] }[] | null {
  const name = asked.normalize('NFC').replace(OTHER_KIND, ' ');
  // "Konto" by itself is still something to look for.
  const typed = plain(name.replace(ACCOUNT, ' ')) ? name.replace(ACCOUNT, ' ') : name;
  const q = plain(typed);
  if (q.length < 2) return null;
  const words = typed.split(/[\s-]+/).map(plain).filter(Boolean);
  const begun = new Set(words.map((_, i) => words.slice(0, i + 1).join('')));
  const found = new Map<string, { at: number; countries: string[] }>();
  for (const [country, banks] of Object.entries(BANKS))
    for (const bank of banks) {
      const at = Math.min(...bank.split('|').map(plain).map((n) => (begun.has(n) ? 0 : n.includes(q) ? n.indexOf(q) : Infinity)));
      if (at === Infinity) continue;
      const name = bank.split('|')[0];
      const known = found.get(name);
      if (known) known.countries.push(country);
      else found.set(name, { at, countries: [country] });
    }
  return [...found].sort(([a, x], [b, y]) => Number(x.at > 0) - Number(y.at > 0) || a.localeCompare(b)).map(([name, f]) => ({ name, countries: f.countries }));
}
