/* The words of the home page, in its own order: one month, from the statement to the night after it.
   What the page shares with the app, the legal pages and the checks (the hero, the example statement,
   the feature list, the prices) is in copy.ts. English is the source; Dutch and German are written by
   hand, never machine-translated. `{…}` is filled in by the page. */

import type { Locale } from './copy';

/** The first line and the golden one after it. */
interface Head {
  head: string;
  italic: string;
}
interface Card {
  head: string;
  body: string;
}

export interface Story {
  nav: { menu: string; month: string; rooms: string; bank: string; install: string; cloud: string; faq: string };
  hero: { install: string; demo: string; cloud: string; scroll: string };
  statement: { from: Card };
  acts: { named: Card; month: Card };
  /** The free amount, and what is left of it once one of the five `items` is bought. */
  number: Head & { perDay: string; over: string; items: [string, string, string, string, string] };
  month: { today: string };
  learn: Head & { body: string; asks: string; knows: string; once: string; next: string; always: string };
  rooms: Head & { envelopes: Card; subs: Card; worth: Card; ask: Card; normal: Card; zen: Card };
  show: Head & { body: string; demo: string; slider: string };
  trust: Head & { body: string; you: string };
  self: Head & { body: string; needs: string; guide: string };
  /** Balance Cloud is not open and has no date (#2073): every sentence here speaks in the future. */
  cloud: Head & { body: string; price: string; monthly: string; honest: string; close: string };
  compare: Head;
  /** Which banks it can read: a word on the disc, and what it stands for under it. */
  banks: Card & { big: string; what: string; also: string };
  /** What we will carry, and the little that is left for the reader. */
  lift: Head & { body: string; parts: [string, string, string] };
  choice: { self: string; cloud: string; selfDoes: string; cloudDoes: string };
  /** Support through GitHub Sponsors: a contribution, never a sale, so nothing is promised for it. */
  /** `nav` is the word in the header, where the German one has to be short. */
  support: { nav: string; head: string; body: string; honest: string; pick: string; amount: string; other: string };
  /** The bank finder: what it says while somebody types (`page/BankFinder.tsx`). */
  finder: { open: string; head: string; label: string; placeholder: string; hint: string; yes: string; other: string; personal: string; no: string; all: string; us: string; checked: string };
  /** Who makes it, in the maker's own voice. */
  maker: Head & { why: string; money: string; reach: string; code: string };
  /** `card` names the card an answer opens. */
  faq: Head & { items: { q: string; a: string; card?: 'support' | 'find-bank' }[] };
}

const en: Story = {
  nav: { menu: 'Chapters', month: 'Your month', rooms: 'What it does', bank: 'Your bank', install: 'Install it', cloud: 'Cloud', faq: 'Questions' },
  hero: { install: 'Put it on your own server', demo: 'Try the demo', cloud: 'No server? See the Cloud', scroll: 'Scroll down' },
  statement: {
    from: { head: 'This is what your bank gives you.', body: 'Codes, card numbers, capital letters. Good luck with it.' } },
  acts: {
    named: { head: 'This is what Balance makes of it.', body: 'Codes turn into names. Every payment finds its place, and what you explain once, it remembers.' },
    month: { head: 'Your month, before it happens.', body: 'Every bill on its own day, including the ones still to come.' } },
  number: {
    head: 'Go on,', italic: 'buy something.',
    perDay: 'That is {amount} a day, through {date}.',
    over: 'That does not fit. You would be {amount} short before the month is over.',
    items: ['Coffee', 'Dinner out', 'Weekend away', 'New laptop', 'New sofa'],
  },
  month: { today: 'today' },
  learn: {
    head: 'It learns', italic: 'from you.',
    body: 'File a payment once, and Balance knows the next one. It has to ask you less and less. Run Balance yourself, and all it learns stays on your own server.',
    asks: 'Sports & Fitness?', knows: 'Sports & Fitness', once: 'You say yes, once', next: 'Next month', always: 'And every month after' },
  rooms: {
    head: 'Everything about your money,', italic: 'in its place.',
    envelopes: { head: 'Know what each paycheck is for.', body: 'Set aside what you need, before it is gone.' },
    subs: { head: 'No subscription forgotten.', body: 'Balance finds them by itself and warns you before a notice deadline slips by.' },
    worth: { head: 'All that you have, in one line.', body: 'Accounts, investments, crypto and your home, in your own currency.' },
    ask: { head: 'Just ask.', body: 'In your own words, answered from your own data.' },
    normal: { head: 'Measured against you.', body: 'Not against a budget from a book. Balance knows what is normal for you.' },
    zen: { head: 'Too much? Turn on Zen.', body: 'The same figures. The detail rests until you ask for it.' } },
  show: { head: 'By day.', italic: 'And by night.', body: 'The real app, with an invented household in it. Drag the line.', demo: 'Click around in it', slider: 'Between the light and the dark theme' },
  trust: {
    head: 'Nobody is reading', italic: 'over your shoulder.',
    body: 'Run Balance yourself, and it lives on your own server. It can look at your bank and nothing more: it cannot pay, and it cannot change a thing. What it learns about you stays with you.', you: 'You',
  },
  self: {
    head: 'One line.', italic: 'And it is yours.',
    body: 'Paste it on a server with Debian or Ubuntu, and the installer does the rest. Free, and it stays free.',
    needs: 'Needs Debian 12+ or Ubuntu 22.04+, with 3 GB of memory and 2 CPUs.', guide: 'Read the install guide',
  },
  cloud: {
    head: 'No server?', italic: 'No problem.',
    body: 'Not everyone wants to look after a computer. That is what Balance Cloud will be for: exactly the same Balance, while we take care of the server, the updates and the backups. All you will do is open it.',
    price: '{year} a year', monthly: 'or {month} month to month',
    honest: 'Your data will then sit on our server, and technically we can reach it. We would rather tell you that now.', close: 'Close',
  },
  banks: {
    head: 'Works with your bank.', body: 'Read-only. Balance can see your money, never move it.',
    big: 'US', what: 'and Canada, through SimpleFIN Bridge',
    also: 'Also in 31 countries in Europe, the UK included, through Enable Banking. Anywhere else, import your bank statements.',
  },
  lift: { head: 'We will do the lifting.', italic: 'You will just open it.', body: 'No commands, no updates, nothing to look after. Exactly the same Balance, with every feature.', parts: ['Server', 'Updates', 'Backups'] },
  choice: { self: 'Yourself', cloud: 'Cloud', selfDoes: 'You do the updates and backups', cloudDoes: 'We do the updates and backups' },
  compare: { head: 'The same Balance.', italic: 'You pick where it lives.' },
  support: {
    nav: 'Support Balance', head: 'Support Balance',
    body: 'Your contribution helps pay for the making of Balance. You pay through GitHub Sponsors, in US dollars, and you need a GitHub account for that.',
    honest: 'It is a contribution, not a purchase. You get nothing in return, no Balance Cloud subscription either, and Balance itself stays free.',
    pick: 'Pick a one-time amount', amount: '${n}', other: 'Another amount',
  },
  finder: {
    open: 'Look up your bank', head: 'Does Balance work with your bank?', label: 'The name of your bank', placeholder: 'For example Barclays',
    hint: 'Type at least two letters.', yes: 'Yes, you can connect your personal account at:',
    other: 'We only looked up personal accounts. Whether a business account, a savings account or a credit card works too, we cannot say here: look in the full list below.', personal: 'A personal account you can connect at:',
    no: 'We do not have this name in our short list. That does not mean it does not work: look in the full list below. And you can always import your bank statements.',
    all: 'The full list for Europe', us: 'US and Canada: SimpleFIN Bridge',
    checked: 'We looked these banks up at Enable Banking on {day}, for personal accounts. The bank itself decides what it lets through, so it can change. What you type here stays in your browser.',
  },
  maker: {
    head: 'Who makes', italic: 'Balance?',
    why: 'I am Mark Frelink, and I make Balance. It has one question to answer: how much can I still spend this month, once everything that is coming has been taken off?',
    money: 'You can run it yourself for free, with every feature, and the code is open for anyone to read. I want to earn from Balance Cloud later on, where the server, the updates and the backups are taken care of. Until then, contributions help. I do not sell your data, and there are no ads.',
    reach: 'A question, or something that does not work? Write to', code: 'or tell me on GitHub',
  },
  faq: {
    head: 'Still', italic: 'wondering?',
    items: [
      { q: 'Does it work with my bank?', a: 'In 31 European countries, the UK included, Balance connects through Enable Banking. In the US and Canada it uses SimpleFIN Bridge. Anywhere else you import the statements your bank gives you: CAMT.053, MT940, OFX or CSV.', card: 'find-bank' },
      { q: 'Can Balance move my money?', a: 'No. The bank connection is read-only: Balance sees your balances and transactions and cannot make a payment. It never sees your bank login either.' },
      { q: 'I am not technical. Can I use it?', a: 'Using it, yes. Installing it takes a server and a little courage, or a friend who has both. Balance Cloud is for everyone else. It is not open yet and there is no date yet.' },
      { q: 'What does it cost?', a: 'Running it yourself is free, with every feature. An Enable Banking key is free as well; SimpleFIN Bridge is a paid subscription of its own.' },
      { q: 'Can I support Balance?', a: 'Gladly. You contribute once, an amount of your own choosing, through GitHub Sponsors.', card: 'support' },
      { q: 'What if you stop?', a: 'Then your Balance keeps running. It is open source under AGPL-3.0, on your own server, and anyone may carry on with the code.' },
    ],
  },
};

const nl: Story = {
  nav: { menu: 'Hoofdstukken', month: 'Je maand', rooms: 'Wat het doet', bank: 'Je bank', install: 'Zelf installeren', cloud: 'Cloud', faq: 'Vragen' },
  hero: { install: 'Zet het op je eigen server', demo: 'Probeer de demo', cloud: 'Geen server? Bekijk de Cloud', scroll: 'Scroll naar beneden' },
  statement: {
    from: { head: 'Dit krijg je van je bank.', body: 'Codes, pasnummers, hoofdletters. Zoek het zelf maar uit.' } },
  acts: {
    named: { head: 'Dit maakt Balance ervan.', body: 'Codes worden namen. Elke betaling krijgt een plek, en wat je één keer uitlegt, onthoudt het.' },
    month: { head: 'Je hele maand ligt al voor je.', body: 'Elke rekening op zijn eigen dag, ook de rekeningen die nog moeten komen.' } },
  number: {
    head: 'Toe maar,', italic: 'koop iets.',
    perDay: 'Dat is {amount} per dag, tot en met {date}.',
    over: 'Dit past niet. Je komt {amount} tekort voordat de maand om is.',
    items: ['Koffie', 'Uit eten', 'Weekendje weg', 'Nieuwe laptop', 'Nieuw bankstel'],
  },
  month: { today: 'vandaag' },
  learn: {
    head: 'Het leert', italic: 'van jou.',
    body: 'Deel een betaling één keer in, en Balance herkent de volgende zelf. Zo hoeft het je steeds minder te vragen. Draai je Balance zelf, dan blijft alles wat het leert op je eigen server.',
    asks: 'Sport & Fitness?', knows: 'Sport & Fitness', once: 'Jij zegt één keer ja', next: 'De maand erna', always: 'En elke maand daarna' },
  rooms: {
    head: 'Alles over je geld,', italic: 'op zijn plek.',
    envelopes: { head: 'Geef elke euro een taak.', body: 'Zet apart wat je nodig hebt, voordat het op is.' },
    subs: { head: 'Geen abonnement meer vergeten.', body: 'Balance vindt ze zelf en waarschuwt je voordat een opzegtermijn verloopt.' },
    worth: { head: 'Alles wat je hebt, in één lijn.', body: 'Rekeningen, beleggingen, crypto en je huis, in je eigen munt.' },
    ask: { head: 'Vraag het gewoon.', body: 'In je eigen woorden, met antwoord uit je eigen gegevens.' },
    normal: { head: 'Vergeleken met jezelf.', body: 'Niet met een gemiddelde uit een boekje. Balance weet wat voor jou normaal is.' },
    zen: { head: 'Te veel? Zet Zen aan.', body: 'Dezelfde cijfers. De details rusten tot jij erom vraagt.' } },
  show: { head: 'Overdag.', italic: 'En ’s avonds.', body: 'De echte app, met een verzonnen huishouden erin. Sleep de lijn.', demo: 'Klik er zelf doorheen', slider: 'Tussen het lichte en het donkere thema' },
  trust: {
    head: 'Niemand kijkt', italic: 'over je schouder mee.',
    body: 'Draai je Balance zelf, dan staat het op je eigen server. Het kan bij je bank alleen meekijken: niet betalen en niets veranderen. Wat het over je leert, blijft bij jou.', you: 'Jij',
  },
  self: {
    head: 'Eén regel.', italic: 'En het is van jou.',
    body: 'Plak hem op een server met Debian of Ubuntu, en de installatie doet de rest. Gratis, en dat blijft het.',
    needs: 'Nodig: Debian 12+ of Ubuntu 22.04+, met 3 GB geheugen en 2 processorkernen.', guide: 'Lees de installatiegids',
  },
  cloud: {
    head: 'Geen server?', italic: 'Geen probleem.',
    body: 'Niet iedereen wil een computer onderhouden. Daar komt Balance Cloud voor: precies dezelfde Balance, terwijl wij zorgen voor de server, de updates en de back-ups. Jij hoeft hem straks alleen maar te openen.',
    price: '{year} per jaar', monthly: 'of {month} per maand',
    honest: 'Je gegevens staan dan op onze server, en technisch kunnen wij erbij. Dat zeggen we liever nu al.', close: 'Sluiten',
  },
  banks: {
    head: 'Werkt met jouw bank.', body: 'Alleen lezen. Balance kan je geld zien, maar nooit verplaatsen.',
    big: '31', what: 'landen in Europa, het VK meegerekend, via Enable Banking',
    also: 'Ook in de VS en Canada, via SimpleFIN Bridge. En elders importeer je je afschriften.',
  },
  lift: { head: 'Wij tillen.', italic: 'Jij opent hem straks.', body: 'Geen commando’s, geen updates, geen omkijken. Precies dezelfde Balance, met alle functies.', parts: ['Server', 'Updates', 'Back-ups'] },
  choice: { self: 'Zelf', cloud: 'Cloud', selfDoes: 'Updates en back-ups doe je zelf', cloudDoes: 'Updates en back-ups doen wij' },
  compare: { head: 'Dezelfde Balance.', italic: 'Jij kiest waar hij staat.' },
  support: {
    nav: 'Steun Balance', head: 'Steun Balance',
    body: 'Met een bijdrage help je mee om Balance te kunnen maken. Je betaalt via GitHub Sponsors, in Amerikaanse dollars, en hebt daar een GitHub-account voor nodig.',
    honest: 'Het is een bijdrage, geen aankoop. Je krijgt er niets voor terug, ook geen abonnement op Balance Cloud. En Balance zelf blijft gratis.',
    pick: 'Kies een eenmalig bedrag', amount: '{n} dollar', other: 'Een ander bedrag',
  },
  finder: {
    open: 'Zoek je bank op', head: 'Werkt Balance met jouw bank?', label: 'De naam van je bank', placeholder: 'Bijvoorbeeld Rabobank',
    hint: 'Typ minstens twee letters.', yes: 'Ja, je privérekening kun je koppelen bij:',
    other: 'We hebben alleen privérekeningen nagekeken. Of een zakelijke rekening, een spaarrekening of een creditcard ook kan, weten we hier niet: kijk in de volledige lijst hieronder.', personal: 'Een privérekening kun je koppelen bij:',
    no: 'Deze naam staat niet in ons korte lijstje. Dat wil niet zeggen dat het niet werkt: kijk hieronder in de volledige lijst. En je afschriften importeren kan altijd.',
    all: 'De volledige lijst voor Europa', us: 'VS en Canada: SimpleFIN Bridge',
    checked: 'We hebben deze banken op {day} opgezocht bij Enable Banking, voor privérekeningen. De bank bepaalt zelf wat ze doorgeeft, dus het kan veranderen. Wat je hier typt, blijft in je browser.',
  },
  maker: {
    head: 'Wie maakt', italic: 'Balance?',
    why: 'Ik ben Mark Frelink en ik maak Balance. Het moet één vraag beantwoorden: wat kan ik deze maand nog uitgeven, als alles wat nog komt eraf is?',
    money: 'Zelf draaien is gratis, met alle functies, en iedereen kan de code lezen. Verdienen wil ik later met Balance Cloud, waar de server, de updates en de back-ups voor je geregeld zijn. Tot die tijd helpen bijdragen. Je gegevens verkoop ik niet, en advertenties staan er niet in.',
    reach: 'Een vraag, of werkt er iets niet? Mail naar', code: 'of laat het weten op GitHub',
  },
  faq: {
    head: 'Nog', italic: 'vragen?',
    items: [
      { q: 'Werkt het met mijn bank?', a: 'In 31 Europese landen, het VK meegerekend, koppelt Balance via Enable Banking. In de VS en Canada gaat het via SimpleFIN Bridge. Daarbuiten importeer je de afschriften van je bank: CAMT.053, MT940, OFX of CSV.', card: 'find-bank' },
      { q: 'Kan Balance bij mijn geld?', a: 'Nee. De koppeling met je bank is alleen lezen: Balance ziet je saldi en transacties en kan niets betalen. Je inloggegevens van de bank krijgt het ook nooit te zien.' },
      { q: 'Ik ben niet technisch. Kan ik het gebruiken?', a: 'Gebruiken wel. Voor het installeren heb je een server nodig en een beetje lef, of een vriend die allebei heeft. Voor alle anderen komt Balance Cloud. Die is nog niet open en een datum is er nog niet.' },
      { q: 'Wat kost het?', a: 'Zelf draaien is gratis, met alle functies. Een sleutel van Enable Banking is ook gratis; SimpleFIN Bridge is een eigen, betaald abonnement.' },
      { q: 'Kan ik Balance steunen?', a: 'Graag. Je draagt één keer bij, met een bedrag dat je zelf kiest, via GitHub Sponsors.', card: 'support' },
      { q: 'En als jullie stoppen?', a: 'Dan blijft jouw Balance gewoon draaien. Het is open source onder AGPL-3.0, het staat op je eigen server, en iedereen mag met de code verder.' },
    ],
  },
};

const de: Story = {
  nav: { menu: 'Kapitel', month: 'Dein Monat', rooms: 'Was es kann', bank: 'Deine Bank', install: 'Selbst installieren', cloud: 'Cloud', faq: 'Fragen' },
  hero: { install: 'Auf deinem eigenen Server', demo: 'Demo ausprobieren', cloud: 'Kein Server? Zur Cloud', scroll: 'Nach unten scrollen' },
  statement: {
    from: { head: 'Das bekommst du von deiner Bank.', body: 'Codes, Kartennummern, Großbuchstaben. Viel Spaß damit.' } },
  acts: {
    named: { head: 'Das macht Balance daraus.', body: 'Aus Codes werden Namen. Jede Zahlung bekommt ihren Platz, und was du einmal erklärst, merkt es sich.' },
    month: { head: 'Dein Monat, bevor er passiert.', body: 'Jede Rechnung an ihrem Tag, auch die, die noch kommen.' } },
  number: {
    head: 'Na los,', italic: 'kauf dir was.',
    perDay: 'Das sind {amount} am Tag, bis einschließlich {date}.',
    over: 'Das passt nicht. Dir fehlen {amount}, bevor der Monat um ist.',
    items: ['Kaffee', 'Essen gehen', 'Wochenendtrip', 'Neuer Laptop', 'Neues Sofa'],
  },
  month: { today: 'heute' },
  learn: {
    head: 'Es lernt', italic: 'von dir.',
    body: 'Ordne eine Zahlung einmal ein, und Balance erkennt die nächste von selbst. So muss es dich immer seltener fragen. Betreibst du Balance selbst, bleibt alles, was es lernt, auf deinem eigenen Server.',
    asks: 'Sport & Fitness?', knows: 'Sport & Fitness', once: 'Du sagst einmal Ja', next: 'Im Monat darauf', always: 'Und jeden weiteren Monat' },
  rooms: {
    head: 'Alles rund um dein Geld,', italic: 'an seinem Platz.',
    envelopes: { head: 'Gib jedem Euro eine Aufgabe.', body: 'Leg beiseite, was du brauchst, bevor es weg ist.' },
    subs: { head: 'Kein Abo mehr vergessen.', body: 'Balance findet sie von selbst und warnt dich, bevor eine Kündigungsfrist abläuft.' },
    worth: { head: 'Alles, was du hast, in einer Linie.', body: 'Konten, Anlagen, Krypto und dein Zuhause, in deiner eigenen Währung.' },
    ask: { head: 'Frag einfach.', body: 'In deinen eigenen Worten, beantwortet aus deinen eigenen Daten.' },
    normal: { head: 'Verglichen mit dir selbst.', body: 'Nicht mit einem Durchschnitt aus dem Ratgeber. Balance weiß, was für dich normal ist.' },
    zen: { head: 'Zu viel? Schalte Zen ein.', body: 'Dieselben Zahlen. Die Details ruhen, bis du danach fragst.' } },
  show: { head: 'Am Tag.', italic: 'Und am Abend.', body: 'Die echte App, mit einem erfundenen Haushalt darin. Zieh die Linie.', demo: 'Klick dich selbst durch', slider: 'Zwischen hellem und dunklem Design' },
  trust: {
    head: 'Niemand schaut dir', italic: 'über die Schulter.',
    body: 'Betreibst du Balance selbst, liegt es auf deinem eigenen Server. Bei deiner Bank kann es nur mitlesen: nichts bezahlen und nichts ändern. Was es über dich lernt, bleibt bei dir.', you: 'Du',
  },
  self: {
    head: 'Eine Zeile.', italic: 'Und es gehört dir.',
    body: 'Füg sie auf einem Server mit Debian oder Ubuntu ein, den Rest macht die Installation. Kostenlos, und das bleibt so.',
    needs: 'Du brauchst: Debian 12+ oder Ubuntu 22.04+, 3 GB Arbeitsspeicher und 2 CPU-Kerne.', guide: 'Zur Installationsanleitung',
  },
  cloud: {
    head: 'Kein Server?', italic: 'Kein Problem.',
    body: 'Nicht jeder will sich um einen Computer kümmern. Dafür kommt Balance Cloud: genau dasselbe Balance, während wir uns um den Server, die Updates und die Backups kümmern. Du musst es dann nur noch öffnen.',
    price: '{year} im Jahr', monthly: 'oder {month} im Monat',
    honest: 'Deine Daten liegen dann auf unserem Server, und technisch kommen wir heran. Das sagen wir dir lieber jetzt schon.', close: 'Schließen',
  },
  banks: {
    head: 'Funktioniert mit deiner Bank.', body: 'Nur lesen. Balance sieht dein Geld, bewegen kann es keinen Cent.',
    big: '31', what: 'Länder in Europa, Großbritannien eingeschlossen, über Enable Banking',
    also: 'Auch in den USA und Kanada, über SimpleFIN Bridge. Und überall sonst importierst du deine Kontoauszüge.',
  },
  lift: { head: 'Wir tragen die Last.', italic: 'Du öffnest es dann nur noch.', body: 'Keine Befehle, keine Updates, kein Kümmern. Genau dasselbe Balance, mit allen Funktionen.', parts: ['Server', 'Updates', 'Backups'] },
  choice: { self: 'Selbst', cloud: 'Cloud', selfDoes: 'Updates und Backups machst du', cloudDoes: 'Updates und Backups machen wir' },
  compare: { head: 'Dasselbe Balance.', italic: 'Du entscheidest, wo.' },
  support: {
    nav: 'Unterstützen', head: 'Balance unterstützen',
    body: 'Mit einem Beitrag hilfst du mit, dass Balance entstehen kann. Du bezahlst über GitHub Sponsors, in US-Dollar, und brauchst dafür ein GitHub-Konto.',
    honest: 'Es ist ein Beitrag, kein Kauf. Du bekommst nichts dafür, auch kein Abo für Balance Cloud. Und Balance selbst bleibt kostenlos.',
    pick: 'Wähle einen einmaligen Betrag', amount: '{n} Dollar', other: 'Ein anderer Betrag',
  },
  finder: {
    open: 'Such deine Bank', head: 'Funktioniert Balance mit deiner Bank?', label: 'Der Name deiner Bank', placeholder: 'Zum Beispiel Sparkasse',
    hint: 'Gib mindestens zwei Buchstaben ein.', yes: 'Ja, dein Privatkonto kannst du verbinden bei:',
    other: 'Wir haben nur Privatkonten nachgeschlagen. Ob auch ein Geschäftskonto, ein Sparkonto oder eine Kreditkarte geht, können wir hier nicht sagen: Schau unten in die vollständige Liste.', personal: 'Ein Privatkonto kannst du verbinden bei:',
    no: 'Dieser Name steht nicht auf unserer kurzen Liste. Das heißt nicht, dass es nicht geht: Schau unten in die vollständige Liste. Und deine Kontoauszüge kannst du immer importieren.',
    all: 'Die vollständige Liste für Europa', us: 'USA und Kanada: SimpleFIN Bridge',
    checked: 'Wir haben diese Banken am {day} bei Enable Banking nachgeschlagen, für Privatkonten. Die Bank entscheidet selbst, was sie weitergibt, deshalb kann es sich ändern. Was du hier eingibst, bleibt in deinem Browser.',
  },
  maker: {
    head: 'Wer macht', italic: 'Balance?',
    why: 'Ich bin Mark Frelink und mache Balance. Es soll eine Frage beantworten: Was kann ich diesen Monat noch ausgeben, wenn alles abgezogen ist, was noch kommt?',
    money: 'Selbst betreiben ist kostenlos, mit allen Funktionen, und jeder kann den Code lesen. Verdienen möchte ich später mit Balance Cloud, wo Server, Updates und Backups für dich erledigt sind. Bis dahin helfen Beiträge. Deine Daten verkaufe ich nicht, und Werbung gibt es keine.',
    reach: 'Eine Frage, oder etwas funktioniert nicht? Schreib an', code: 'oder sag es mir auf GitHub',
  },
  faq: {
    head: 'Noch', italic: 'Fragen?',
    items: [
      { q: 'Funktioniert es mit meiner Bank?', a: 'In 31 europäischen Ländern, Großbritannien eingeschlossen, verbindet sich Balance über Enable Banking. In den USA und Kanada läuft es über SimpleFIN Bridge. Überall sonst importierst du die Auszüge deiner Bank: CAMT.053, MT940, OFX oder CSV.', card: 'find-bank' },
      { q: 'Kann Balance an mein Geld?', a: 'Nein. Die Verbindung zu deiner Bank ist nur lesend: Balance sieht Kontostände und Umsätze und kann nichts bezahlen. Auch deine Anmeldedaten bekommt es nie zu sehen.' },
      { q: 'Ich bin nicht technisch. Kann ich es nutzen?', a: 'Nutzen ja. Zum Installieren brauchst du einen Server und ein bisschen Mut, oder jemanden im Freundeskreis, der beides hat. Für alle anderen kommt Balance Cloud. Sie ist noch nicht geöffnet, und ein Datum gibt es noch nicht.' },
      { q: 'Was kostet es?', a: 'Selbst betreiben ist kostenlos, mit allen Funktionen. Ein Schlüssel von Enable Banking ist ebenfalls kostenlos; SimpleFIN Bridge ist ein eigenes, kostenpflichtiges Abo.' },
      { q: 'Kann ich Balance unterstützen?', a: 'Sehr gern. Du trägst einmal bei, mit einem Betrag, den du selbst wählst, über GitHub Sponsors.', card: 'support' },
      { q: 'Und wenn ihr aufhört?', a: 'Dann läuft dein Balance einfach weiter. Es ist Open Source unter AGPL-3.0, es liegt auf deinem eigenen Server, und jeder darf mit dem Code weitermachen.' },
    ],
  },
};

export const STORY: Record<Locale, Story> = { en, nl, de };
