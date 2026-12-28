/* ─── Landing copy, per locale ────────────────────────────────────────────────
   What the home page shares with the app, the legal pages and the checks; the words
   of its story are in story.ts. English is the base; NL and DE are hand-written
   native copy (never machine-translated). */

export type Locale = 'en' | 'nl' | 'de';

interface Tile {
  name: string;
  body: string;
}

/** One row of the example statement: the description as the bank exports it, the name the bank
    delivers with it, and what Balance makes of it. `cat` is the app's own name for the category
    (`categoryNames` in the app's message files); the row Balance asks about and the own-account
    transfer carry none. `recurring` marks a bill the recurring detection knows. */
interface StatementRow {
  day: number;
  text: string;
  party: string;
  amount: number;
  cat?: string;
  kind?: 'held' | 'transfer';
  recurring?: boolean;
}

/** The example month: its statement, the bills still to come, and the three lines under the free
    amount in the app's own words (`safeToSpend.*` in the app's message files). All invented. */
export interface UntangleCopy {
  rows: StatementRow[];
  upcoming: { day: number; party: string; cat: string; amount: number }[];
  cardsDue: number;
  buffer: string;
  bills: string;
  cards: string;
}

export interface Copy {
  nav: { features: string };
  /** The core sentences, held by scripts/check_core_sentences.py. `{month}` in `freeLabel` is the
      reader's own, so it cannot go stale between deploys; the amount is an example. */
  hero: { head1: string; headItalic: string; sub: string; freeLabel: string };
  /** What the picture of the app shows, for who cannot see it: an invented household. */
  board: { alt: string };
  untangle: UntangleCopy;
  openSource: { link: string; facts: string[] };
  everything: { head: string; headItalic: string; sub: string };
  /** The four headings of the feature list; where each group begins is in page/End.tsx. */
  tileGroups: string[];
  tiles: Tile[];
  pricing: {
    cloudName: string;
    selfPrice: string;
    /** Balance Cloud is not open and has no date (the owner, 5 October 2026, #2073). At the launch
        this goes, the Cloud's sentences in story.ts go to the present, and the heads get the offer. */
    cloudNotOpen: string;
    /** What limits our reach into a Cloud customer's data. Folded on the page, never dropped: a
        concession without its limits is the half a privacy page must not keep. */
    privacyCloudMore: string;
    /** English only (#1797): the currency switch's name. Its presence is what puts the switch
        € / $ / £ on the page. */
    currency?: { label: string };
  };
  cta: { head: string; headItalic: string };
  /** The licence line at the foot of the page. */
  footerLegal: string;
  /** The three legal pages' names, and their chrome in the reader's language: the way back, and
      (not in English) the sentence saying their text is English for now. Each rendered only while
      its switch (PRIVACY_ENABLED, CLOUD_LEGAL_ENABLED in config.ts) is true. */
  legal: { privacy: string; terms: string; impressum: string; back: string; englishOnly?: string };
  /** The waitlist's card. It sends nothing itself: `send` opens the reader's own mail program with
      `subject` and `message` filled in ({email} is what they typed). */
  waitlist: {
    sub: string;
    label: string;
    placeholder: string;
    button: string;
    send: string;
    how: string;
    subject: string;
    message: string;
    opened: string;
    invalid: string;
    byHand: string;
    privacy: string;
  };
  /** The share card (`?og`): the hero's head. */
  og: { head1: string; headItalic: string };
  cards: { copyCommand: string };
}

const en: Copy = {
  nav: { features: 'Features' },
  hero: {
    head1: "See what's left",
    headItalic: 'before you spend it.',
    sub: "Balance brings your checking, savings and credit cards together, sorts your transactions and asks about the ones it can't be sure of, and shows what you can still spend this month.",
    freeLabel: 'Still free to spend in {month}',
  },
  board: {
    alt: 'The Balance dashboard in Zen, with an invented household: net worth with its line, safe to spend with its bar, income, expenses, cash flow and well-being, where the money went, and spending per day.',
  },
  untangle: {
    rows: [
      { day: 1, text: 'DIRECT DEP HOLLOWAY DESIGN CO PAYROLL PPD ID: 9112', party: 'Holloway Design Co', amount: 3860, cat: 'Salary' },
      { day: 1, text: 'ACH DEBIT MAPLECREST APTS WEB PMT ID: 4471820', party: 'Maplecrest Apts', amount: -1650, cat: 'Rent & Mortgage', recurring: true },
      { day: 2, text: 'POS DEBIT GREENLEAF MARKET 118 PORTLAND OR CARD 0917', party: 'Greenleaf Market', amount: -74.36, cat: 'Groceries' },
      { day: 3, text: 'ACH DEBIT CASCADE POWER & LIGHT AUTOPAY', party: 'Cascade Power & Light', amount: -96.2, cat: 'Gas, Water & Electricity', recurring: true },
      { day: 6, text: 'POS DEBIT BLUE KETTLE CAFE PORTLAND OR CARD 0917', party: 'Blue Kettle Cafe', amount: -14.85, cat: 'Food & Drinks' },
      { day: 7, text: 'ZELLE PAYMENT TO K BROOKS CONF# PP0R7XK2', party: 'K. Brooks', amount: -60, kind: 'held' },
      { day: 8, text: 'ONLINE TRANSFER TO SAV ...7310 REF# IB0DQ4', party: 'Savings ····7310', amount: -400, kind: 'transfer' },
      { day: 9, text: 'POS DEBIT RIVERLINE TRANSIT FARE PORTLAND OR CARD 0917', party: 'Riverline Transit', amount: -32.5, cat: 'Transport' },
      { day: 11, text: 'ACH DEBIT STREAMHOUSE MEMBERSHIP', party: 'StreamHouse', amount: -12.99, cat: 'Subscriptions', recurring: true },
    ],
    upcoming: [
      { day: 18, party: 'Pinecone Wireless', cat: 'Phone & Internet', amount: 65 },
      { day: 24, party: 'Harborline Mutual', cat: 'Insurance', amount: 118.4 },
    ],
    cardsDue: 86.6,
    buffer: 'Available buffer',
    bills: 'Upcoming bills this month',
    cards: 'Card balances due',
  },
  openSource: {
    link: 'Read the code on GitHub',
    facts: ['AGPL-3.0', 'Runs on your own hardware', 'No telemetry', 'No account needed'],
  },
  everything: {
    head: 'Every feature you need.',
    headItalic: "Nothing you don't.",
    sub: 'Self-hosted Balance ships with the full feature set out of the box — every feature, no add-ons, no paywalls.',
  },
  tileGroups: ['Getting the data in', 'Making sense of it', 'Looking ahead', 'Yours to run'],
  tiles: [
    { name: 'Bank sync', body: 'Live connections via Enable Banking in Europe and the UK, and SimpleFIN in the US and Canada.' },
    { name: 'CAMT.053, MT940, OFX & CSV import', body: 'CAMT.053, MT940, OFX and QFX, and CSV exports read by their column headers — parsed, deduplicated and merged automatically.' },
    { name: 'Auto deduplication', body: 'Every transaction has a stable key, so syncing twice never creates duplicates.' },
    { name: 'Duplicate detection', body: 'Look-alikes across two imports are surfaced as suspects and merged reversibly — hidden, never deleted.' },
    { name: 'Inter-account transfers', body: 'Both sides of a transfer between your own accounts are matched and linked, so neither counts as spending.' },
    { name: 'Receipt inbox with OCR', body: 'Photo or PDF receipts; the amount and the date are read, and the receipt is linked to its transaction.' },
    { name: 'Smart categorization', body: 'Rules that file a payment by a word you choose — and a correction on one transaction is remembered for everything from that counterparty.' },
    { name: 'Asks instead of guessing', body: 'What Balance cannot file with certainty becomes one question per counterparty — with its last payments and, where it has one, its proposal one click away.' },
    { name: 'AI Financial Copilot', body: 'Ask anything about your money in plain language, answered from local data.' },
    { name: 'Rich transaction details', body: 'Notes, tags and attachments; split one payment across multiple categories.' },
    { name: 'Bulk actions', body: 'Select any transactions and give them one category or the same tags together — and any row you filed yourself can go back to automatic.' },
    { name: 'Net worth tracking', body: 'All accounts and investments in one chart, in your base currency at daily ECB FX rates.' },
    { name: 'Investments', body: 'ETFs, stocks, pensions and property you value yourself; crypto wallets read from the chain and priced live.' },
    { name: 'Zen', body: 'Zen keeps the same numbers and lets the detail rest until you ask for it. One switch moves between the two.' },
    { name: 'Envelope budgeting', body: 'Month-by-month envelopes with carry-over, a board you order yourself, and a correction in a past month that works through every month after it.' },
    { name: 'Targets and auto-assign', body: 'Eight kinds of target and eight ways to fill them — one press covers overspending, funds every target and counts what is still due this month.' },
    { name: 'Safe to spend', body: 'One number for what is genuinely free this month, once the bills still to come and your credit-card balances are set aside. Savings stay out of it.' },
    { name: 'Savings goals', body: 'Set a target and deadline; Balance calculates the pace and tracks you to it.' },
    { name: 'Your month, your dates', body: 'A budget month that starts on payday rather than the 1st — Balance finds your salary itself.' },
    { name: 'End-of-month forecast', body: 'A 6-month rolling baseline with outlier resistance and income smoothing.' },
    { name: 'Subscription intelligence', body: 'Auto-detects recurring charges with billing cycles and renewal warnings.' },
    { name: 'Bills still to come', body: 'Every recurring charge Balance recognizes that is still to leave this month, each on its expected day.' },
    { name: 'Spending pulse', body: 'A bar per day with the peak marked, and a weekday histogram under it — the day that is always expensive.' },
    { name: 'Smart alerts', body: 'Budget overruns, low balance and expiring bank tokens, surfaced before they bite.' },
    { name: 'Apprise notifications', body: 'Push alerts and monthly reports to Slack, Telegram, Discord, email and 60+ channels.' },
    { name: 'Report Builder', body: 'Drag-and-drop P&L, cash flow and net-worth statements, exported as multi-page PDF.' },
    { name: 'Self-hosted, free forever', body: 'Run the whole app on your own hardware under AGPL-3.0 — no telemetry, no account, no artificial limits.' },
    { name: 'Encrypted backups', body: 'Fernet-encrypted .bkp archives, safe to store on any drive without exposing data.' },
    { name: 'TOTP + WebAuthn 2FA', body: 'Authenticator apps and hardware security keys (passkeys) built in from day one.' },
    { name: 'Instant Mobile App', body: 'Install on phone or desktop in seconds with a fluid, native-app feel.' },
    { name: '22 languages', body: 'English, Dutch, German, French and 18 more — with a live locale switcher.' },
    { name: 'Full REST API', body: 'A documented REST API to automate syncs, pull reports or integrate your tools.' },
    { name: 'Dark mode', body: 'A carefully crafted dark theme using warm dark tones — easy on the eyes for late-night budget sessions.' },
  ],
  pricing: {
    cloudName: 'Balance Cloud',
    selfPrice: 'Free',
    cloudNotOpen: 'Balance Cloud is not open yet — there is no date yet',
    privacyCloudMore:
      'What limits that: what is encrypted on disk — your two-factor secret, your SimpleFIN access, your notification channels and the backup you download — guards against a stolen disk or a copied backup, not against us: the key sits on the same server. It does not cover the Enable Banking key and the copilot API key you bring; those sit on that server as files. The bank connection is read-only, and nothing is sold, mined or shared. If you want a server nobody else can reach, self-hosting is the honest choice — and it stays free.',
    currency: { label: 'Currency' } },
  cta: {
    head: 'Spend without',
    headItalic: 'second-guessing.',
  },
  footerLegal: '© 2026 Balance · Open source, AGPL-3.0',
  legal: { privacy: 'Privacy', terms: 'Terms', impressum: 'Imprint', back: 'Back to balance' },
  waitlist: {
    sub: 'Balance Cloud opens when it is ready, and there is no date yet. Put yourself on the list and you get one short note when it does. Nothing else.',
    label: 'Your email address',
    placeholder: 'you@example.com',
    button: 'Join the waitlist',
    send: 'Open my mail',
    how: 'The button opens your own mail program with the message ready. Nothing is sent until you send it.',
    subject: 'Balance Cloud waitlist',
    message: 'Please put me on the waitlist for Balance Cloud.\n\nMy email address: {email}',
    opened: 'Your mail program is opening with the message. Send it, and you are on the list.',
    invalid: "That doesn't look like an email address.",
    byHand: 'Nothing opens? Write to',
    privacy: 'We use your email address only for that one note, and take it off the list when you ask.',
  },
  cards: {
    copyCommand: 'Copy command',
  },
  og: {
    head1: "See what's left",
    headItalic: 'before you spend it.',
  },
};

const nl: Copy = {
  nav: { features: 'Functies' },
  hero: {
    head1: 'Weet waar je staat.',
    headItalic: 'Weet wat je kunt uitgeven.',
    sub: 'Balance brengt je financiën bij elkaar en maakt er één helder beeld van: wat je hebt, wat je kunt uitgeven en wat je aandacht nodig heeft.',
    freeLabel: 'Nog vrij te besteden in {month}',
  },
  board: {
    alt: 'Het dashboard van Balance in Zen, met een verzonnen huishouden: vermogen met zijn lijn, vrij te besteden met zijn balk, inkomsten, uitgaven, kasstroom en welzijn, waar het geld heen ging, en uitgaven per dag.',
  },
  untangle: {
    rows: [
      { day: 1, text: 'SEPA Overboeking  Naam: Bureau Vermeer B.V.  Omschrijving: Salaris', party: 'Bureau Vermeer B.V.', amount: 3420, cat: 'Salaris' },
      { day: 1, text: 'SEPA Incasso  Naam: Woonstichting De Linde  Machtiging: WL-20311  Omschrijving: Huur', party: 'Woonstichting De Linde', amount: -1150, cat: 'Huur & hypotheek', recurring: true },
      { day: 2, text: 'BEA, Betaalpas  Supermarkt Korenbloem,PAS042  NR:7R1A4  ZWOLLE', party: 'Supermarkt Korenbloem', amount: -63.48, cat: 'Boodschappen' },
      { day: 3, text: 'SEPA Incasso  Naam: Energie Noordwind B.V.  Machtiging: EN-88412  Omschrijving: Termijnbedrag', party: 'Energie Noordwind B.V.', amount: -128, cat: 'Gas, Water & Licht', recurring: true },
      { day: 6, text: 'Betaalautomaat  CCV*Lunchroom Het Pleintje  PAS042  ZWOLLE', party: 'Lunchroom Het Pleintje', amount: -18.4, cat: 'Eten & drinken' },
      { day: 7, text: 'iDEAL  S. de Boer  Omschrijving: bedankt!', party: 'S. de Boer', amount: -45, kind: 'held' },
      { day: 8, text: 'Online bankieren  Naar Spaarrekening NL20 INGB 0001 2345 67', party: 'Spaarrekening', amount: -300, kind: 'transfer' },
      { day: 9, text: 'BEA, Betaalpas  Parkeergarage Stadshart,PAS042  ZWOLLE', party: 'Parkeergarage Stadshart', amount: -24.6, cat: 'Vervoer' },
      { day: 11, text: 'SEPA Incasso  Naam: StreamHuis B.V.  Machtiging: SH-50917  Omschrijving: Abonnement', party: 'StreamHuis B.V.', amount: -12.99, cat: 'Abonnementen', recurring: true },
    ],
    upcoming: [
      { day: 18, party: 'Kabelhuis Internet', cat: 'Telefoon en internet', amount: 45 },
      { day: 24, party: 'Zorgverzekeraar De Waal', cat: 'Verzekering', amount: 142.35 },
    ],
    cardsDue: 74.65,
    buffer: 'Beschikbare buffer',
    bills: 'Aankomende betalingen deze maand',
    cards: 'Openstaand op je creditcards',
  },
  openSource: {
    link: 'Lees de code op GitHub',
    facts: ['AGPL-3.0', 'Draait op je eigen hardware', 'Geen telemetrie', 'Geen account nodig'],
  },
  everything: {
    head: 'Elke functie die je nodig hebt.',
    headItalic: 'Niets wat je niet nodig hebt.',
    sub: 'Self-hosted Balance komt met de volledige functieset uit de doos — elke functie, geen add-ons, geen betaalmuren.',
  },
  tileGroups: ['De data naar binnen', 'Er wijs uit worden', 'Vooruitkijken', 'In eigen beheer'],
  tiles: [
    { name: 'Banksync', body: 'Live koppelingen via Enable Banking in Europa en het VK, en SimpleFIN in de VS en Canada.' },
    { name: 'CAMT.053-, MT940-, OFX- & CSV-import', body: 'CAMT.053, MT940, OFX en QFX, en CSV-exports die op hun kolomkoppen worden gelezen — automatisch geparseerd, ontdubbeld en samengevoegd.' },
    { name: 'Automatische ontdubbeling', body: 'Elke transactie heeft een stabiele sleutel, dus twee keer syncen maakt nooit dubbele transacties.' },
    { name: 'Dubbele transacties opsporen', body: 'Lijkt iets uit twee imports op elkaar, dan komt het als verdachte boven en voeg je het omkeerbaar samen — verborgen, nooit weggegooid.' },
    { name: 'Overboekingen tussen rekeningen', body: 'Beide kanten van een overboeking tussen je eigen rekeningen worden aan elkaar gekoppeld, dus geen van beide telt als uitgave.' },
    { name: 'Bonnen-inbox met OCR', body: 'Foto- of PDF-bonnen; bedrag en datum worden herkend, en de bon wordt aan zijn transactie gekoppeld.' },
    { name: 'Slimme categorisatie', body: 'Regels die een betaling indelen aan de hand van een woord dat jij kiest — en een correctie op één transactie onthoudt Balance voor de hele tegenpartij.' },
    { name: 'Vraagt in plaats van te gokken', body: 'Wat Balance niet zeker kan indelen, wordt één vraag per tegenpartij — met de laatste betalingen erbij en, als Balance er een heeft, het voorstel, met één klik te bevestigen.' },
    { name: 'AI Financial Copilot', body: 'Vraag in gewone taal alles over je geld, beantwoord vanuit lokale data.' },
    { name: 'Rijke transactiedetails', body: 'Notities, tags en bijlagen; splits één betaling over meerdere categorieën.' },
    { name: 'Bulkacties', body: 'Vink transacties aan en geef ze samen één categorie of dezelfde tags — en elke transactie die je zelf hebt ingedeeld, kan terug naar automatisch.' },
    { name: 'Vermogen volgen', body: 'Alle rekeningen en beleggingen in één grafiek, in je basisvaluta tegen dagelijkse ECB-wisselkoersen.' },
    { name: 'Beleggingen', body: "ETF's, aandelen, pensioen en vastgoed waardeer je zelf; cryptowallets worden van de chain gelezen en live gewaardeerd." },
    { name: 'Zen', body: 'Zen houdt dezelfde getallen en laat de details rusten tot je erom vraagt. Eén schakelaar wisselt tussen de twee.' },
    { name: 'Begroten met enveloppen', body: 'Maandelijkse enveloppen met overdracht, een bord in jouw eigen volgorde, en een correctie in een voorbije maand die doorwerkt in elke maand erna.' },
    { name: 'Streefbedragen en automatisch toewijzen', body: 'Acht soorten streefbedrag en acht manieren om ze te vullen — één druk dekt het rood, vult elk streefbedrag en telt mee wat er deze maand nog vervalt.' },
    { name: 'Vrij te besteden', body: 'Eén getal voor wat er deze maand echt vrij is, nadat de vaste lasten die nog komen en het saldo van je creditcards opzij staan. Je spaargeld telt niet mee.' },
    { name: 'Spaardoelen', body: 'Stel een doel en deadline in; Balance berekent het tempo en houdt je op koers.' },
    { name: 'Jouw maand, jouw datums', body: 'Een begrotingsmaand die begint op de dag dat je salaris komt, niet op de 1e — Balance vindt je salaris zelf.' },
    { name: 'Eind-van-de-maand-prognose', body: 'Een voortschrijdende basislijn over 6 maanden, bestand tegen uitschieters en met inkomstenafvlakking.' },
    { name: 'Abonnementen-inzicht', body: 'Herkent terugkerende transacties automatisch, met facturatiecycli en verlengwaarschuwingen.' },
    { name: 'Aankomende betalingen', body: 'Elke terugkerende betaling die Balance herkent en die deze maand nog van je rekening gaat, op de dag waarop ze verwacht wordt.' },
    { name: 'Uitgavenpatroon', body: 'Een balk per dag met de piek gemarkeerd, en eronder een weekdag-histogram — de dag die altijd duur is.' },
    { name: 'Slimme meldingen', body: 'Begrotingsoverschrijdingen, laag saldo en verlopende banktokens, gesignaleerd voordat ze bijten.' },
    { name: 'Apprise-meldingen', body: 'Push-meldingen en maandrapporten naar Slack, Telegram, Discord, e-mail en 60+ kanalen.' },
    { name: 'Rapportbouwer', body: 'Sleep-en-neerzet winst-en-verlies-, kasstroom- en vermogensoverzichten, geëxporteerd als meerpagina-PDF.' },
    { name: 'Self-hosted, voor altijd gratis', body: 'Draai de hele app op je eigen hardware onder AGPL-3.0 — geen telemetrie, geen account, geen kunstmatige limieten.' },
    { name: 'Versleutelde back-ups', body: 'Met Fernet versleutelde .bkp-archieven, veilig op elke schijf op te slaan zonder data bloot te geven.' },
    { name: 'TOTP + WebAuthn 2FA', body: 'Authenticator-apps en hardware-beveiligingssleutels (passkeys), vanaf dag één ingebouwd.' },
    { name: 'Direct een mobiele app', body: 'Installeer in seconden op telefoon of desktop, met een vloeiend, native gevoel.' },
    { name: '22 talen', body: 'Engels, Nederlands, Duits, Frans en 18 meer — met een live taalwisselaar.' },
    { name: 'Volledige REST-API', body: 'Een gedocumenteerde REST-API om syncs te automatiseren, rapporten op te halen of je tools te koppelen.' },
    { name: 'Donkere modus', body: 'Een zorgvuldig ontworpen donker thema met warme, donkere tinten — rustig voor je ogen tijdens late begrotingssessies.' },
  ],
  pricing: {
    cloudName: 'Balance Cloud',
    selfPrice: 'Gratis',
    cloudNotOpen: 'Balance Cloud is nog niet open — een datum is er nog niet',
    privacyCloudMore:
      'Wat dat begrenst: wat versleuteld op schijf staat — je tweestapscode, je SimpleFIN-toegang, je meldingskanalen en de back-up die je downloadt — beschermt tegen een gestolen schijf of een gekopieerde back-up, niet tegen ons: de sleutel staat op dezelfde server. Het dekt de Enable Banking-sleutel en de copilot-API-sleutel die je meebrengt niet; die staan daar als bestanden. De bankkoppeling is alleen-lezen, en er wordt niets verkocht, doorzocht of gedeeld. Wil je een server waar niemand anders bij kan, dan is zelf hosten de eerlijke keuze — en die blijft gratis.',
  },
  cta: {
    head: 'Weet waar je staat,',
    headItalic: 'en wat je kunt uitgeven.',
  },
  footerLegal: '© 2026 Balance · Open source, AGPL-3.0',
  legal: {
    privacy: 'Privacy', terms: 'Voorwaarden', impressum: 'Colofon', back: 'Terug naar balance',
    englishOnly: 'Deze tekst is er voorlopig alleen in het Engels.',
  },
  waitlist: {
    sub: 'Balance Cloud gaat open zodra het klaar is, en een datum is er nog niet. Zet jezelf op de lijst, dan krijg je één kort bericht als het zover is. Meer niet.',
    label: 'Je e-mailadres',
    placeholder: 'jij@voorbeeld.nl',
    button: 'Op de wachtlijst',
    send: 'Open mijn mail',
    how: 'De knop opent je eigen mailprogramma, met het bericht al klaar. Er gaat pas iets weg als jij het verstuurt.',
    subject: 'Wachtlijst Balance Cloud',
    message: 'Zet mij op de wachtlijst voor Balance Cloud.\n\nMijn e-mailadres: {email}',
    opened: 'Je mailprogramma gaat open met het bericht. Verstuur het, dan sta je op de lijst.',
    invalid: 'Dat lijkt geen e-mailadres.',
    byHand: 'Gaat er niets open? Mail naar',
    privacy: 'We gebruiken je e-mailadres alleen voor dat ene bericht en halen het van de lijst als je dat vraagt.',
  },
  cards: {
    copyCommand: 'Commando kopiëren',
  },
  og: {
    head1: 'Weet waar je staat.',
    headItalic: 'Weet wat je kunt uitgeven.',
  },
};

const de: Copy = {
  nav: { features: 'Funktionen' },
  hero: {
    head1: 'Wissen, wo du stehst.',
    headItalic: 'Wissen, was du ausgeben kannst.',
    sub: 'Balance bringt deine Finanzen zusammen und macht daraus ein klares Bild: was du hast, was du ausgeben kannst und was deine Aufmerksamkeit braucht.',
    freeLabel: 'Noch frei verfügbar im {month}',
  },
  board: {
    alt: 'Das Balance-Dashboard in Zen, mit einem erfundenen Haushalt: Vermögen mit seiner Linie, frei verfügbar mit seinem Balken, Einnahmen, Ausgaben, Cashflow und Gesundheit, wohin das Geld ging, und Ausgaben pro Tag.',
  },
  untangle: {
    rows: [
      { day: 1, text: 'Lohn/Gehalt  Weber & Stein Planung GmbH  Gehalt', party: 'Weber & Stein Planung GmbH', amount: 3240, cat: 'Gehalt' },
      { day: 1, text: 'Dauerauftrag  Hausverwaltung Lindenhof GmbH  Miete Whg. 3', party: 'Hausverwaltung Lindenhof GmbH', amount: -980, cat: 'Miete & Hypothek', recurring: true },
      { day: 2, text: 'Kartenzahlung girocard  MARKTHALLE KORN//Freiburg/DE', party: 'Markthalle Korn', amount: -58.73, cat: 'Lebensmittel' },
      { day: 3, text: 'SEPA-Lastschrift  Stadtwerke Talbach  Abschlag Strom  Mandat SWT-40213', party: 'Stadtwerke Talbach', amount: -112, cat: 'Strom/Gas/Wasser', recurring: true },
      { day: 6, text: 'Kartenzahlung girocard  CAFE ALTSTADT//Freiburg/DE', party: 'Café Altstadt', amount: -16.9, cat: 'Essen & Trinken' },
      { day: 7, text: 'Echtzeitüberweisung  S. Bauer  Danke!', party: 'S. Bauer', amount: -50, kind: 'held' },
      { day: 8, text: 'Umbuchung  auf Sparkonto DE68 2105 0170 0012 3456 78', party: 'Sparkonto', amount: -250, kind: 'transfer' },
      { day: 9, text: 'Kartenzahlung girocard  FAHRKARTENAUTOMAT TALBACH//Freiburg/DE', party: 'Fahrkartenautomat Talbach', amount: -28.4, cat: 'Auto & Verkehr' },
      { day: 11, text: 'SEPA-Lastschrift  StreamHaus GmbH  Abo  Mandat STH-77120', party: 'StreamHaus GmbH', amount: -12.99, cat: 'Abos', recurring: true },
    ],
    upcoming: [
      { day: 18, party: 'Funkhaus Mobil', cat: 'Telefon & Internet', amount: 39.95 },
      { day: 24, party: 'Talbacher Versicherung', cat: 'Versicherungen', amount: 86.4 },
    ],
    cardsDue: 64.9,
    buffer: 'Puffer',
    bills: 'Anstehende Zahlungen diesen Monat',
    cards: 'Kreditkartensalden fällig',
  },
  openSource: {
    link: 'Den Code auf GitHub lesen',
    facts: ['AGPL-3.0', 'Läuft auf deiner eigenen Hardware', 'Keine Telemetrie', 'Kein Konto nötig'],
  },
  everything: {
    head: 'Jede Funktion, die du brauchst.',
    headItalic: 'Nichts, was du nicht brauchst.',
    sub: 'Selbst gehostet kommt Balance mit dem vollen Funktionsumfang out of the box — jede Funktion, keine Add-ons, keine Paywalls.',
  },
  tileGroups: ['Die Daten hinein', 'Sinn daraus machen', 'Vorausschauen', 'In deiner Hand'],
  tiles: [
    { name: 'Bankabgleich', body: 'Live-Verbindungen über Enable Banking in Europa und Großbritannien und SimpleFIN in den USA und Kanada.' },
    { name: 'CAMT.053-, MT940-, OFX- & CSV-Import', body: 'CAMT.053, MT940, OFX und QFX sowie CSV-Exporte, die anhand ihrer Spaltenköpfe gelesen werden — automatisch geparst, dedupliziert und zusammengeführt.' },
    { name: 'Automatische Deduplizierung', body: 'Jeder Umsatz hat einen stabilen Schlüssel, zweimaliges Abgleichen erzeugt also nie Duplikate.' },
    { name: 'Duplikate aufspüren', body: 'Ähnliches aus zwei Importen taucht als Verdacht auf und wird umkehrbar zusammengeführt — ausgeblendet, nie gelöscht.' },
    { name: 'Umbuchungen zwischen Konten', body: 'Beide Seiten einer Umbuchung zwischen eigenen Konten werden verknüpft, also zählt keine davon als Ausgabe.' },
    { name: 'Beleg-Eingang mit OCR', body: 'Foto- oder PDF-Belege; Betrag und Datum werden erkannt, und der Beleg wird mit seinem Umsatz verknüpft.' },
    { name: 'Intelligente Kategorisierung', body: 'Regeln, die eine Zahlung anhand eines Wortes deiner Wahl zuordnen — und eine Korrektur an einem Umsatz merkt sich Balance für alles von diesem Zahlungspartner.' },
    { name: 'Fragt statt zu raten', body: 'Was Balance nicht sicher zuordnen kann, wird zu einer Frage pro Zahlungspartner — mit den letzten Zahlungen und, wo es einen gibt, dem Vorschlag, mit einem Klick bestätigt.' },
    { name: 'KI-Finanzassistent', body: 'Frag in normaler Sprache alles über dein Geld, beantwortet aus lokalen Daten.' },
    { name: 'Umfangreiche Umsatzdetails', body: 'Notizen, Schlagwörter und Anhänge; teile eine Zahlung auf mehrere Kategorien auf.' },
    { name: 'Massenaktionen', body: 'Markiere beliebige Umsätze und gib ihnen gemeinsam eine Kategorie oder dieselben Schlagwörter — und jeden Umsatz, den du selbst zugeordnet hast, kannst du wieder auf automatisch zurücksetzen.' },
    { name: 'Vermögens-Tracking', body: 'Alle Konten und Anlagen in einem Diagramm, in deiner Basiswährung zu täglichen EZB-Wechselkursen.' },
    { name: 'Anlagen', body: 'ETFs, Aktien, Altersvorsorge und Immobilien bewertest du selbst; Krypto-Wallets werden von der Chain gelesen und live bewertet.' },
    { name: 'Zen', body: 'Zen behält dieselben Zahlen und lässt die Details ruhen, bis du danach fragst. Ein Schalter wechselt zwischen beiden.' },
    { name: 'Umschlag-Budgetierung', body: 'Monatliche Umschläge mit Übertrag, eine Übersicht in deiner eigenen Reihenfolge, und eine Korrektur in einem vergangenen Monat, die in jedem Monat danach weiterwirkt.' },
    { name: 'Zielbeträge und automatisch zuweisen', body: 'Acht Arten von Zielbeträgen und acht Wege, sie zu füllen — ein Druck deckt Überziehungen, füllt jedes Ziel und rechnet ein, was diesen Monat noch fällig wird.' },
    { name: 'Frei verfügbar', body: 'Eine Zahl für das, was diesen Monat wirklich frei ist — nachdem die noch anstehenden Fixkosten und deine Kreditkartensalden beiseitegelegt sind. Ersparnisse bleiben außen vor.' },
    { name: 'Sparziele', body: 'Setz ein Ziel und eine Frist; Balance berechnet das Tempo und hält dich auf Kurs.' },
    { name: 'Dein Monat, deine Daten', body: 'Ein Budgetmonat, der am Zahltag beginnt statt am Ersten — Balance findet dein Gehalt selbst.' },
    { name: 'Monatsend-Prognose', body: 'Eine gleitende Basislinie über 6 Monate, robust gegen Ausreißer und mit Einkommensglättung.' },
    { name: 'Abo-Erkennung', body: 'Erkennt wiederkehrende Abbuchungen automatisch, mit Abrechnungszyklen und Verlängerungswarnungen.' },
    { name: 'Anstehende Zahlungen', body: 'Jede wiederkehrende Zahlung, die Balance erkennt und die diesen Monat noch vom Konto geht, jeweils an ihrem erwarteten Tag.' },
    { name: 'Ausgabenrhythmus', body: 'Ein Balken pro Tag mit markiertem Spitzenwert und darunter ein Wochentags-Histogramm — der Tag, der immer teuer ist.' },
    { name: 'Intelligente Warnungen', body: 'Budgetüberschreitungen, niedriger Saldo und ablaufende Bank-Tokens, gemeldet, bevor sie zubeißen.' },
    { name: 'Apprise-Benachrichtigungen', body: 'Push-Warnungen und Monatsberichte an Slack, Telegram, Discord, E-Mail und 60+ Kanäle.' },
    { name: 'Berichtsgenerator', body: 'Per Drag-and-drop GuV-, Cashflow- und Vermögensübersichten, exportiert als mehrseitiges PDF.' },
    { name: 'Selbst gehostet, für immer kostenlos', body: 'Betreibe die ganze App auf deiner eigenen Hardware unter AGPL-3.0 — keine Telemetrie, kein Konto, keine künstlichen Limits.' },
    { name: 'Verschlüsselte Backups', body: 'Mit Fernet verschlüsselte .bkp-Archive, sicher auf jedem Laufwerk zu speichern, ohne Daten preiszugeben.' },
    { name: 'TOTP + WebAuthn 2FA', body: 'Authenticator-Apps und Hardware-Sicherheitsschlüssel (Passkeys), von Tag eins an eingebaut.' },
    { name: 'Sofort eine mobile App', body: 'In Sekunden auf Handy oder Desktop installiert, mit flüssigem, nativem Gefühl.' },
    { name: '22 Sprachen', body: 'Englisch, Niederländisch, Deutsch, Französisch und 18 weitere — mit Live-Sprachumschalter.' },
    { name: 'Vollständige REST-API', body: 'Eine dokumentierte REST-API, um Abgleiche zu automatisieren, Berichte abzurufen oder deine Tools anzubinden.' },
    { name: 'Dunkelmodus', body: 'Ein sorgfältig gestalteter Dunkelmodus in warmen dunklen Tönen — angenehm für die Augen bei späten Budget-Sessions.' },
  ],
  pricing: {
    cloudName: 'Balance Cloud',
    selfPrice: 'Kostenlos',
    cloudNotOpen: 'Balance Cloud ist noch nicht geöffnet — ein Datum gibt es noch nicht',
    privacyCloudMore:
      'Was das begrenzt: Was verschlüsselt auf der Platte liegt — dein Zwei-Schritt-Geheimnis, dein SimpleFIN-Zugang, deine Meldungskanäle und das Backup, das du herunterlädst — schützt gegen eine gestohlene Platte oder ein kopiertes Backup, nicht gegen uns: Der Schlüssel liegt auf demselben Server. Den Enable-Banking-Schlüssel und den Assistent-API-Schlüssel, die du mitbringst, deckt es nicht; die liegen dort als Dateien. Die Bankverbindung ist nur lesend, und es wird nichts verkauft, durchsucht oder weitergegeben. Willst du einen Server, an den sonst niemand herankommt, ist Selbsthosten die ehrliche Wahl — und die bleibt kostenlos.',
  },
  cta: {
    head: 'Wissen, wo du stehst,',
    headItalic: 'und was du ausgeben kannst.',
  },
  footerLegal: '© 2026 Balance · Open Source, AGPL-3.0',
  legal: {
    privacy: 'Datenschutz', terms: 'AGB', impressum: 'Impressum', back: 'Zurück zu balance',
    englishOnly: 'Diesen Text gibt es vorerst nur auf Englisch.',
  },
  waitlist: {
    sub: 'Balance Cloud öffnet, sobald es fertig ist, und ein Datum gibt es noch nicht. Setz dich auf die Liste, dann bekommst du eine kurze Nachricht, wenn es so weit ist. Sonst nichts.',
    label: 'Deine E-Mail-Adresse',
    placeholder: 'du@beispiel.de',
    button: 'Auf die Warteliste',
    send: 'Meine Mail öffnen',
    how: 'Der Knopf öffnet dein eigenes Mailprogramm, die Nachricht steht schon darin. Verschickt wird erst etwas, wenn du es abschickst.',
    subject: 'Warteliste Balance Cloud',
    message: 'Bitte setzt mich auf die Warteliste für Balance Cloud.\n\nMeine E-Mail-Adresse: {email}',
    opened: 'Dein Mailprogramm öffnet sich mit der Nachricht. Schick sie ab, dann stehst du auf der Liste.',
    invalid: 'Das sieht nicht nach einer E-Mail-Adresse aus.',
    byHand: 'Es öffnet sich nichts? Schreib an',
    privacy: 'Wir nutzen deine E-Mail-Adresse nur für diese eine Nachricht und nehmen sie von der Liste, wenn du es möchtest.',
  },
  cards: {
    copyCommand: 'Befehl kopieren',
  },
  og: {
    head1: 'Wissen, wo du stehst.',
    headItalic: 'Wissen, was du ausgeben kannst.',
  },
};

export const COPY: Record<string, Copy> = { en, nl, de };

export const LOCALE_LABEL: Record<Locale, string> = { en: 'EN', nl: 'NL', de: 'DE' };
