<!-- help
group: system
order: 1
summary: Das Ganze auf einer Seite – was von selbst ankommt, was Balance daraus errechnet, und die paar Dinge, die nur du beisteuern kannst.
keywords: Überblick, wie es funktioniert, was ist das, Orientierung, abgeleitet, berechnet, eigene Daten, Datenschutz, nur lesend, offline, selbst gehostet, Gesamtbild
-->

# Was Balance mit deinem Geld macht

Balance rührt dein Geld nie an. Die App liest, was deine Bank ohnehin weiß, rechnet aus, was das bedeutet, und zeigt es dir. Alles in der App gehört zu einer von drei Arten, und wenn du weißt, welche Art du gerade vor dir hast, sind die meisten Fragen beantwortet, bevor du sie stellst.

:::key Die drei Arten

**Gemeldet.** Deine Bank hat es gesagt. Umsätze, Salden auf verknüpften Konten.

**Abgeleitet.** Balance hat es aus dem Gemeldeten errechnet. Kategorien, Umbuchungen, Budgets, Prognosen, Vermögen – jede Zahl auf dem Dashboard.

**Angegeben.** Du hast es gesagt. Manuelle Konten und ihre Salden, dein Haus, deine Hypothek, deine Regeln, deine Korrekturen.

Etwas anderes gibt es hier nicht. Eine Zahl, die dich überrascht, ist abgeleitet, und ihre Eingaben sind entweder gemeldet oder angegeben – die Frage lautet also immer *welche Eingabe fehlt oder ist falsch*, nie *ist die App kaputt*.

:::

## Was von selbst ankommt {#what-arrives-on-its-own}

Verknüpfte Banken werden im Hintergrund abgeglichen. Jeder Abgleich fügt hinzu, was neu ist, und aktualisiert, was sich geändert hat. **Ein regulärer Abgleich löscht nie etwas** – das ist eine Zusage, keine Tendenz.

Eine Bankverbindung hält so lange, wie deine Bank sie gewährt, oft 90 Tage, und muss dann mit einer einzigen Anmeldung bei deiner Bank erneuert werden. Beim Erneuern bleibt jeder Umsatz erhalten, den du schon hast. Siehe [Deine Banken](../banks-and-consent.md).

## Was Balance errechnet {#what-balance-works-out}

Sobald ein Umsatz ankommt, entscheidet Balance zwei Dinge über ihn.

**Ist das eine Bewegung zwischen deinen eigenen Konten?** Dann ist es keine Ausgabe – nichts hat deinen Haushalt verlassen. Das erkennt Balance nur, wenn die App *beide* Konten sehen kann, und diese eine Bedingung sorgt für mehr überraschende Zahlen als alles andere zusammen. Siehe [Umbuchungen zwischen deinen eigenen Konten](../moving-money.md).

**Wofür war das?** Vier Schritte, der Reihe nach, und beim ersten, der eine Antwort hat, ist Schluss – angefangen bei dem, was *du* früher schon entschieden hast. Von sich aus legt Balance die Antwort nur dort ab, wo dieser Schritt bei dieser Art von Zahlung – die nennt der Code deiner Bank – nach eigener Messung 98 von 100 Mal richtig liegt; der Rest wartet als Frage auf dich. Siehe [Kategorien und Regeln](../categories-and-rules.md).

Alles andere folgt aus diesen beiden: was du ausgegeben hast, was übrig ist, was noch kommt und wie viel Vermögen du hast.

## Was nur du sagen kannst {#what-only-you-can-say}

Balance sieht nicht:

- **Konten bei einer Bank, die du nicht verknüpft hast** – füge sie über das Konten-Panel auf dem Dashboard hinzu, mit dem heutigen Saldo ([Salden](../balances.md))
- **was du besitzt, das kein Geld ist** – ein Haus, ein Auto ([Ein Haus, ein Auto, eine Hypothek, ein Kredit](../property-and-debt.md))
- **was du schuldest** – eine Hypothek, einen Kredit und von welchem Konto eine Kreditkarte beglichen wird ([Kreditkarten](../credit-cards.md))
- **was du mit dem Guthaben bei deinem Broker gekauft hast** ([Broker und Anlagen](../brokers-and-investments.md))
- **was in einem Vertrag steht** – ein Enddatum, eine Kündigungsfrist ([Was noch kommt](../forecast-and-subscriptions.md))

Nichts davon wird erraten. Eine Zahl, die Balance nicht ehrlich berechnen kann, wird zurückgehalten statt geschätzt – deshalb steht manchmal ein Strich, wo du eine Zahl erwartet hast: Dieser Strich bedeutet *nicht gemessen*, nicht null.

## Die vier Zahlen und was jede zählt {#the-four-figures-and-what-each-one-counts}

Diese vier Zahlen addieren verschiedene Teile derselben Konten. Hinter fast jedem „das passt nicht zusammen“ stecken zwei von ihnen, die verschiedene Fragen beantworten:

| Zahl | zählt |
|---|---|
| **Deine Konten** | was auf den Konten liegt, die du führst |
| **Frei verfügbar** | nur die Girokonten, abzüglich der bekannten anstehenden Zahlungen dieses Monats und dessen, was auf deinen Kreditkarten offen ist ([Frei verfügbar](../safe-to-spend.md)) |
| **Vermögen** | alles, was du besitzt, minus alles, was du schuldest, samt Haus und Hypothek |
| **Ausgaben in diesem Monat** | nur Geld, das deinen Haushalt verlassen hat – also keine Umbuchung auf dein eigenes Sparkonto |

:::figure which-balance-counts-where

## Auf dem Handy {#on-a-phone}

Unter 768 Pixel Breite zeichnet Balance ein eigenes Layout statt einer schmaleren Fassung von diesem hier – ein eigenes Dashboard, eine eigene Umsatzliste und eigene Einstellungen. Jede Themenseite dieser Hilfe sagt unter einer eigenen Überschrift zum Handy (auf den englischen Seiten **On a phone**), was sich für sie ändert; was folgt, ist die Form des Rahmens selbst.

<!-- Hand-translated copy of the generated block "phone-settings" on the English page. scripts/gen_help_tables.py does not rewrite this file: translate it again when that block changes. -->
Das Handy zeichnet seine eigenen drei Tabs – **Dashboard**, **Umsätze**, **Einstellungen** – und hinter dem letzten davon seine eigenen Einstellungen.

**11 dieser Einstellungsbildschirme erledigen ihre Arbeit selbst:** deine verknüpften Banken, dein Gehaltszyklus, Konten, die du von Hand führst, Kategorien, Umschläge, die Kategorisierungs-Engine, Benachrichtigungskanäle, die App-Sperre, dieser Rechner, externe Dienste und Sitzungen.

**7 bestehen nur aus einem Titel und einem Satz** – die Verbindung zum Bankanbieter, SimpleFIN Bridge, der Abgleich, Regeln, Händlernamen, das, was sich der Assistent merkt, und dein Land. Diese nennen die Einstellung und schicken dich zum Ändern an einen größeren Bildschirm. Außerhalb der USA und Kanadas sind es 6: SimpleFIN Bridge gibt es nur dort.

### Der Weg hinein, auf dem Handy {#phone-chrome}

Die Kopfzeile des Handys trägt drei Dinge und nicht mehr: eine Sprachauswahl, eine Glocke für [Benachrichtigungen](../notifications.md) und ein rundes Zeichen mit dem ersten Buchstaben deines Namens. Das letzte ist das einzige Menü des Handys, und – das ist der Teil, den du kennen solltest – **es ist auf dem Handy die einzige Tür zu dieser Hilfe.** In der Kopfzeile gibt es kein Hilfe-Symbol, weil neben den anderen beiden nichts mehr Platz hat.

Tippst du darauf, fährt von unten ein Panel hoch, mit deinem Namen, darunter dem Wort **Angemeldet**, und dann:

- die Wahl **Hell / Dunkel / System**, dieselbe Dreifachwahl wie auf einem größeren Bildschirm
- **Abgleichen**, die [Aktivitätszeile](#activity-row): was läuft und was gelaufen ist, mit **Jetzt abgleichen** am Ende ihrer Liste
- **Dashboard** und **Einstellungen**
- **Help** – diese Hilfe; die Bezeichnung bleibt auch in der deutschen Oberfläche englisch, weil die meisten Seiten dahinter noch englisch sind
- **Wiederherstellungscodes**, **Geräte und Sitzungen** und **Zwei-Faktor-Authentifizierung** – die Sicherheit deines Kontos, die Zeilen, die auf einem größeren Bildschirm das Kontomenü trägt; was jede öffnet, steht unter [Anmelden und sicher bleiben](../security.md)
- **Abmelden**, das vorher nachfragt

Auch die Wortmarke in der Mitte der Kopfzeile ist keine Dekoration: Ein Tipp darauf scrollt den Bildschirm, auf dem du gerade bist, zurück nach oben.

### Was der Zeitraum-Schalter bewegt und was nicht {#phone-period}

Der Zeitraum-Schalter in der Ecke des Handy-Dashboards sieht aus, als würde er den ganzen Bildschirm steuern. Er steuert einen Teil davon, und nichts auf dem Bildschirm sagt, welchen.

**Bewegt sich mit dem Schalter:** der Vermögensblock und die Zahlen für Einnahmen und Ausgaben daneben, die Kategoriebalken sowie die Karten Geldfluss, Ausgabenrhythmus und Einnahmequellen.

**Ignoriert ihn völlig:** [Frei verfügbar](../safe-to-spend.md) ganz oben – die größte Zahl auf dem Bildschirm – und ebenso die Prognose zum Monatsende, der Verlauf von Einnahmen gegen Ausgaben, deine Sparziele, die Abos und die Vermögenslinie. Jede davon zeigt ihr eigenes Zeitfenster, und das war schon immer so.

Steht ein Handy-Dashboard also auf dem letzten Jahr, zeigt es die Ausgaben des letzten Jahres unter dem frei verfügbaren Betrag dieses Monats, ohne dass dazwischen etwas darauf hinweist. Auf einem größeren Bildschirm gibt es dieselbe Aufteilung; dort macht die Kopfzeile deutlicher, welchen Zeitraum sie steuert.

### Wie sich ein Panel von unten verhält {#phone-sheets}

Fast alles, was auf einem größeren Bildschirm ein Dialog oder ein Menü wäre, ist auf dem Handy ein Panel, das von unten hochfährt, und alle verhalten sich gleich. **Escape** schließt eines. Ein Tipp daneben schließt es ebenfalls – außer es enthält ein Formular oder eine Auswahl, die du halb erledigt hast; dort würde ein versehentlicher Tipp Arbeit wegwerfen. Eine Wischbewegung, die innerhalb eines Panels beginnt, schließt es nie, damit du es beim Scrollen durch eine lange Liste nicht aus Versehen schließt.

Auf dem Handy gibt es kein Gespräch mit dem Assistenten – die Zeile **Assistent** in den Einstellungen nennt ihn nur und schickt dich an einen größeren Bildschirm – und keine Befehlspalette, die sich zu erreichen lohnt: Die Palette weiter unten öffnet sich mit einer Taste, und ein Handy hat keine Tastatur, auf der du sie drücken könntest.

## Schnell überallhin {#command-palette}

Keine Schaltfläche in der App öffnet die Befehlspalette, und genau deshalb bekommt sie hier einen eigenen Abschnitt. Drück **Strg+K** – **⌘K** auf einem Mac – und über dem, was du gerade ansiehst, öffnet sich ein Suchfeld. Dieselben Tasten schließen es wieder, ebenso **Esc** und ein Klick auf den abgedunkelten Bereich drumherum. Der einzige Bildschirm, der die Tastenkombination nennt, ist die Tastenliste weiter unten, und diese Liste öffnet sich selbst nur mit einer Taste – auf einem Handy ohne angeschlossene Tastatur gibt es also überhaupt keinen Weg hinein.

Was du tippst, wird mit neun Arten von Einträgen verglichen. Jede Art bekommt in den Ergebnissen ihre eigene Überschrift, und eine Überschrift erscheint nur, wenn darunter etwas passt.

| Gruppe | Was sie enthält |
|---|---|
| **Seiten** | Dashboard, Umsätze, Einblicke – die du auch mit dem Suchwort *Berichte* findest –, Berichtsgenerator, Umschläge – die du auch mit *Budgets* findest – und Einstellungen |
| **Hilfe** | Seiten dieser Hilfe, sobald du tippst, gefunden über Titel, einzeilige Zusammenfassung und Stichwörter |
| **Konten** | deine Konten, nach Name oder IBAN – wählst du eines, öffnet sich die Umsatzliste, gefiltert auf dieses Konto |
| **Kategorien** | deine Kategorien – wählst du eine, öffnet sich die Umsatzliste, gefiltert auf diese Kategorie |
| **Zahlungspartner** | die Zahlungspartner auf den Umsätzen, die deine Wörter finden, jeder nur einmal – wählst du einen, öffnet sich die eigene Seite dieses Zahlungspartners |
| **Sparziele** | deine Sparziele, nach dem Namen des Kontos – wählst du eines, öffnet sich das Konten-Panel, in dem ein Ziel festgelegt wird |
| **Vermögen & Schulden** | was du unter Einstellungen von Hand führst – wählst du etwas davon, öffnet sich diese Seite der Einstellungen |
| **Umsätze** | fünf Umsätze, die die Suche der Umsatzliste zu deiner Eingabe findet, die neuesten zuerst – bei einer Zahl vorne die, die sie über ihren Betrag findet –, mit dem Betrag rechts; wählst du einen, öffnet er sich in demselben Panel, das auch die Liste öffnet |
| **Aktionen** | einen Umsatz hinzufügen, jetzt abgleichen, zwischen hell und dunkel wechseln, das Design wieder deinem System überlassen, die Beträge verbergen, die Tastenkombinationen zeigen |

Die Gruppe **Hilfe** findet die Wörter, um die es auf einer Seite *geht*, und nicht nur ihren Titel – ein Wort wie `runway`, `settlement` oder `WOZ` erreicht die Seite, die es erklärt, obwohl keines davon ein Seitenname ist. Titel, Zusammenfassungen und Stichwörter kommen dort aus der englischen Hilfe, auch wenn es eine Seite schon auf Deutsch gibt; ein englisches Suchwort trifft also besser als ein deutsches. Diese Zeilen werden nach Treffergüte geordnet und auf acht begrenzt, damit ein allgemeines Wort das Feld nicht füllen und die sechs Aktionen unten hinausschieben kann.

Für ein Wort statt eines Ortes ist das Suchfeld oben in dieser Hilfe weiterhin die bessere Tür: Es liest die Seiten selbst statt ihrer einzeiligen Zusammenfassungen und sagt, was es ausgelassen hat. Du erreichst es über das aufgeschlagene Buch in der Kopfzeile, auf dem Handy über deine Initiale.

**Die Palette durchsucht deine Umsätze nach Zahlungspartner und nach Betrag.** Das sagt auch der Platzhaltertext im Suchfeld:

> Seiten, Zahlungspartner, Beträge durchsuchen …

Was du tippst, geht an dieselbe Suche, die auch die Umsatzliste verwendet, über den gesamten Zeitraum und einschließlich der Umbuchungen zwischen deinen eigenen Konten; bei Wörtern sind die angebotenen Zeilen also die neuesten, die die Liste für dieselben Wörter zeigen würde. Eine Zahl wird dort so gelesen wie in der Liste: `42,15` findet die Zeilen mit genau diesem Betrag auf den Cent, bezahlt oder erhalten, denn niemand tippt das Minus, das die Bank gespeichert hat, und `42` ist auch der Anfang eines Betrags – die Palette kann 42,15 also schon anbieten, bevor du die Cent getippt hast. Tippst du eine Zahl, stehen die Zeilen, die sie über ihren Betrag findet, vorne und die, in deren Text sie vorkommt, dahinter, jeweils die neuesten zuerst – eine neuere Zeile, die `42` nur im Text hat, kann 42,15 also nicht aus den fünf verdrängen, eine neuere Zeile mit einem anderen Betrag, der mit `42` beginnt, etwa 420,00, dagegen schon. Nur die Palette ordnet so; die Liste bleibt nach Datum sortiert. Die angebotenen Zahlungspartner sind die auf den zwanzig Zeilen, die deine Wörter finden; ein Zahlungspartner, an den du länger nichts gezahlt hast, kann also fehlen, wenn neuere Zeilen zu denselben Wörtern passen. Diese vier Gruppen warten, bis du etwas tippst, und bieten jeweils höchstens fünf Zeilen an; für mehr oder für die Suchsyntax ist das eigene Suchfeld der Umsatzliste die richtige Tür – siehe [Die Umsatzliste](../the-transaction-list.md). Der Platzhalter verkauft sich trotzdem unter Wert: Hilfeseiten, Konten, Kategorien und die sechs Aktionen werden ebenfalls angeboten.

Der Vergleich ist absichtlich großzügig. Deine Buchstaben müssen im Text in der richtigen Reihenfolge vorkommen, aber nicht direkt nebeneinander – eine Suche aus zwei Buchstaben bringt also eine Menge zurück, und ein Tippfehler findet das Gesuchte oft trotzdem. Mit den Pfeiltasten bewegst du dich durch die Ergebnisse, und **Enter** führt das markierte aus.

**Jetzt abgleichen** ist die einzige Aktion, die fehlschlagen kann, während das Feld noch offen ist. Ein Abgleich, der schon läuft, wird abgelehnt, ebenso eine sechste Anfrage innerhalb einer Minute; in beiden Fällen bleibt die Palette, wo sie ist, und zeigt den Grund darunter:

> Der Abgleich konnte nicht gestartet werden. Bitte warte einen Moment und versuche es erneut.

### Was sie nie finden wird {#palette-limits}

Neun Arten von Einträgen, mehr nicht. Die Palette erreicht kein Budget, keinen gespeicherten Bericht, keinen *Abschnitt* der Einstellungen und keine Seite dieser Hilfe über eine ihrer Überschriften – **Einstellungen** bringt dich an den Anfang der Einstellungen und **Hilfe** an den Anfang einer Seite, egal wie lang diese Seite ist.

Für jedes davon gibt es anderswo eine Tür: für ein Budget [Budgets und Umschläge](../budgets-and-envelopes.md), für einen gespeicherten Bericht [Berichte](../reports.md), für einen Abschnitt der Einstellungen das Scrollen, sobald du dort bist, und für eine Überschrift in dieser Hilfe ein Link innerhalb der Hilfe.

Wenn nichts passt, sagt das Feld es und hört auf:

> Es wurden keine Ergebnisse gefunden

Das ist das Ende des Weges – keine erweiterte Suche, kein Weg zurück zu einer vollständigen Liste, kein Hinweis darauf, was ausgelassen wurde. Das Suchfeld oben in dieser Hilfe kann alle drei, und deshalb ist es für ein Wort die bessere Wahl.

### Das leere Feld und die sechs Aktionen {#palette-actions}

Ist nichts getippt, listet die Palette sechs Seiten, alle deine Konten, alle deine Kategorien und sechs Aktionen. Hilfeseiten, Zahlungspartner, Sparziele, Vermögenswerte und Umsätze warten, bis etwas getippt ist. Das sind Dutzende Zeilen in einem Fenster, das etwa zehn Zeilen hoch ist, und die sechs Aktionen stehen ganz unten – ausgerechnet die einzigen Zeilen, die etwas *tun*, statt irgendwohin zu führen, sind durch Scrollen am schwersten zu erreichen. Tipp einen beliebigen Teil ihres Namens, und sie kommen zu dir.

| Aktion | Was sie tut |
|---|---|
| **Manuellen Umsatz hinzufügen** | geht immer zuerst zur Seite Umsätze und öffnet dort das Formular – sie schickt dich also auch dann dorthin, wenn du schon an einer Stelle warst, an der du einen hättest hinzufügen können |
| **Jetzt abgleichen** | startet einen Abgleich und schließt das Feld, sobald der Abgleich angenommen ist |
| **Design umschalten** | wechselt zwischen hell und dunkel |
| **System** | überlässt die Wahl wieder der Hell-Dunkel-Einstellung deines Systems |
| **Beträge verbergen** / **Beträge anzeigen** | derselbe Schalter wie das Auge in der Kopfzeile – siehe unten |
| **Tastenkombinationen** | öffnet dieselbe Liste, die auch **?** öffnet |

**Design umschalten** legt hell oder dunkel fest, und damit folgt Balance nicht mehr der Hell-Dunkel-Einstellung deines Systems. **System** daneben gibt die Wahl an dein System zurück, sodass die Palette jetzt rückgängig machen kann, was sie getan hat – dieselbe Wahl gibt es auch in der Kopfzeile und auf dem Handy ganz unten in den Einstellungen.

### Die Tasten und wo jede wirkt {#keyboard-shortcuts}

**?** oder **h** öffnet eine Liste aller Tasten, auf die die App hört, und **Tastenkombinationen** in der Gruppe Aktionen der Palette öffnet dieselbe Liste. Was diese Liste dir nicht sagen kann, ist, wo jede Taste wirkt – und das ist bei einigen nicht überall.

| Taste | Was sie tut |
|---|---|
| **⌘K** oder **Strg+K** | öffnet und schließt das Suchfeld oben, von überall, sogar mitten in einem Wort in einem Eingabefeld |
| **?** oder **h** | öffnet die Tastenliste |
| **Esc** | schließt, was gerade offen ist |
| **s** | startet einen Abgleich |
| **n** | öffnet das Formular, um einen Umsatz von Hand einzugeben, überall dort, wo diese Liste gezeichnet wird – auf der Seite Umsätze und auf dem Dashboard, solange dessen Umsatzkarte eingeschaltet ist |
| **/** | springt in das Suchfeld derselben Liste, an denselben zwei Stellen |
| **←** und **→** | vorheriger und nächster Monat, auf dem Dashboard und nirgends sonst |
| **g**, dann **s** | geht zu den Einstellungen, wenn die beiden Tasten innerhalb einer Sekunde aufeinander folgen |
| **a** | öffnet und schließt das Konten-Panel auf dem Dashboard |

Jede Taste außer **⌘K** und **Esc** wird ignoriert, während du tippst; ein Buchstabe, den du in ein Suchfeld tippst, bleibt also ein Buchstabe.

Solange die App gesperrt ist, funktioniert keine Taste, auch **⌘K** nicht.

Die Pfeile sind Monatstasten, keine Zeitraumtasten, und bewegen nur die Kopfzeile des Dashboards selbst und sonst nichts. Steht diese Kopfzeile gerade auf einem Zeitraum oder einem Gehaltsmonat, setzt ein Druck auf einen Pfeil sie auf einen Kalendermonat zurück. Beim Monat deines ältesten Umsatzes halten die Pfeile an, ebenso beim aktuellen. Außerdem wechseln sie den Monat nicht, solange ein Dialog offen ist oder eine Schaltfläche, ein Link oder ein Menü den Fokus hat, damit sie dir beim Wechseln zwischen Bedienelementen nicht in die Quere kommen.

Ein Handy zeichnet sein eigenes Dashboard und seine eigene Umsatzliste, und keines von beiden hört auf die Tasten, die an einen dieser Bildschirme gebunden sind: **n**, **/**, **←** und **→** tun dort nichts. **⌘K**, **?**, **Esc**, **s** sowie **g**, dann **s** funktionieren auf beiden.

Die Liste zeigt auf jedem Rechner **⌘K** an. **Strg+K** (auf englischen Tastaturen Ctrl+K) ist dieselbe Tastenkombination unter Windows und Linux, und das sagt die Liste nicht.

## Was läuft und was gelaufen ist {#activity-row}

Die Zeile **Abgleichen** im Kontomenü – hinter dem Anfangsbuchstaben oben rechts – ist der Ort, an dem sich jeder lange Vorgang zeigt: ein Abgleich, ein Neusortieren, ein Neustart, ein Umlernen des Modells und ein Import. Im Ruhezustand zeigt sie, was sie schon immer gezeigt hat: wann der letzte Abgleich gelungen ist. Solange ein Vorgang läuft, nennt sie ihn und zählt daneben mit – *Import*, *1.240 von 3.000* – und eine dünne Linie am unteren Rand der Zeile füllt sich dabei. Laufen zwei oder mehr, zeigt sie, wie viele es sind, und die Linie folgt dem, der am weitesten vom Ende entfernt ist. Wenn ein Vorgang endet, zeigt die Zeile acht Sekunden lang, wie er ausgegangen ist. Ein fehlgeschlagener Vorgang hinterlässt einen roten Punkt auf dem Symbol der Zeile, und sein Name bleibt dort stehen, bis du die Liste öffnest.

Ein Klick auf die Zeile öffnet die Liste darunter, und das Menü bleibt offen: was jetzt läuft und was in den letzten 24 Stunden beendet wurde oder fehlgeschlagen ist, das Neueste zuerst, je eine Zeile, mit **Jetzt abgleichen** am Ende – das tut, was früher ein Klick auf die Zeile getan hat. Die Liste wird vom Server gelesen und ist daher nach einem Neuladen wieder da – mit einer Ausnahme: Ein fehlgeschlagenes Neusortieren oder Zurücksetzen bleibt nur in Erinnerung, bis der Server das nächste Mal startet. Auf dem Handy steht dieselbe Zeile im Panel hinter deinem Anfangsbuchstaben, mit derselben Liste darunter.

Ein Import läuft wie die anderen Vorgänge auf dem Server: Seine Dateien gehen auf einmal hoch, und du kannst den Importdialog schließen oder neu laden, während sie importiert werden. Die Zeile zählt ihn in Transaktionen, und eine Datei, die sich nicht importieren ließ, bleibt mit dem Grund in der Liste stehen, auch nach dem Neuladen ([Einen Kontoauszug importieren](../importing.md#import-in-flight)).

## Wo deine Daten sind {#where-your-data-is}

Auf diesem Rechner, und das ist schon alles. Balance betreibst du selbst: Es gibt kein Benutzerkonto bei uns und keine Kopie in der Cloud, und nichts aus deinen Buchungsdaten verlässt den Rechner, es sei denn, du richtest eines der unten genannten Dinge ein, die etwas davon senden.

Was den Rechner verlassen kann, alles davon optional oder eng begrenzt:

- **Der Anbieter hinter deiner Bankverbindung**, um deine Konten zu lesen. Nur lesend, und etwas anderes kann er gar nicht. Dein Browser fragt ihn außerdem nach dem Logo jeder Bank, die du verknüpfst, und die Adresse eines Logos nennt die Bank.
- **Kategorievorschläge von Anthropics Modell**, nur wenn du sie unter **Einstellungen → Ablage** einschaltest: der Name eines Zahlungspartners und eine Zeile der Beschreibung, wobei ein Name als Initialen und ein Nachname als Code geschrieben wird – nie ein Betrag, eine Kontonummer oder ein Datum; nur eine bloße Zahl mit bis zu vier Ziffern bleibt im Namen, weil sie meist die Nummer eines Geschäfts ist ([Kategorien und Regeln](../categories-and-rules.md)).
- **Ein Benachrichtigungsdienst**, nur wenn du einen einrichtest ([Benachrichtigungen](../notifications.md)).
- **Ein KI-Anbieter für den Assistenten**, nur wenn du einen wählst – und die Zahlen werden trotzdem immer hier berechnet ([Der Assistent](../copilot.md)).
- **Ein externes Backup**, nur wenn du eines einrichtest, und nur verschlüsselt ([Backups](../backups.md)).
- **E-Mail**, nur wenn du einen Server für ausgehende Mails einrichtest: ein Bericht, den du als PDF oder nach Zeitplan verschickst, und die morgendliche Liste der Hinweise.
- **Öffentliche Abfragen**, die nichts aus deinen Buchungsdaten mitnehmen: die Wechselkurse des Tages, Kryptokurse und die neueste Version auf GitHub. Die einzige Ausnahme ist eine Krypto-Wallet, die du zum Beobachten hinzufügst: Die öffentliche Adresse der Wallet geht an den Block-Explorer.
- **Die Kartenkacheln** rund um den Ort eines Umsatzes, die dein Browser anfordert, wenn du einen Umsatz öffnest: Diese verraten den Ort des geöffneten Umsatzes, bis auf Straßenebene.

**Einstellungen → Externe Dienste** listet jeden davon auf, mit dem, was jeder erhält – [Anmelden und sicher bleiben](../security.md#setting-integrations) geht die Liste durch.

:::figure where-your-data-goes

Auch diese Hilfe ist Teil der App und keine Website. Deshalb funktioniert sie auch, wenn der Rechner offline ist – denn eine Dokumentation, die du nicht erreichst, wenn etwas schiefläuft, ist eine Dokumentation, die du nicht hast.

Zwei Seiten decken den Rest dessen ab, was „auf diesem Rechner“ in der Praxis bedeutet: [Anmelden und sicher bleiben](../security.md) dafür, wer ihn erreichen kann, und [Backups](../backups.md) dafür, was passiert, wenn der Rechner ausfällt – und dort lohnt es sich, früh zu wissen, dass ein nächtliches Backup die Datenbank enthält und **nicht** die zwei Dateien daneben, die eine Wiederherstellung ebenfalls braucht.

## Demo-Modus {#demo-mode}

Eine Installation kann neben der echten eine zweite, unechte Kopie ihrer selbst betreiben. Der Demo-Modus ist **aus**, solange niemand ihn in `backend/.env` einschaltet; auf keinem Bildschirm gibt es einen Schalter dafür, und bei einer normalen Installation existiert nichts aus diesem Abschnitt.

Ist der Demo-Modus eingeschaltet, tut das Backend beim Start zwei Dinge. Es legt für jeden der beiden Demo-Haushalte eine Datenbankdatei an, die gelöscht und von Grund auf neu befüllt wird. Und es startet für jeden eine Kopie des Backends, nur auf Loopback: den niederländischen Haushalt auf Port 8100, den amerikanischen auf 8101. Der Dashboard-Dienst erledigt das Dritte: ein zweites Dashboard auf Port 3001. Englische Browser sehen den amerikanischen Haushalt, alle anderen den niederländischen; `?household=us` oder `?household=nl` in der Adresse wählt aus. Deine eigene Datenbank wird dabei weder eingelesen noch beschrieben noch kopiert.

Der Inhalt der Demo ist erzeugt und nicht geliehen, aus einem festen Startwert, der jedes Mal dieselben Zahlen ergibt: etwa vierzig Monate Umsätze auf acht Konten – ein Girokonto, ein Konto für Fixkosten, zwei Spartöpfe, ein Brokerkonto, eine Kreditkarte, ein Autokredit und PayPal – dazu ein Haus, ein Auto, eine Hypothek, drei Anlagen, eine Krypto-Wallet, Umschläge und Regeln. Das Ganze wird jeden Morgen um drei Uhr von Grund auf neu aufgebaut; alles, was du in die Demo tippst, ist also bis zum Frühstück wieder weg, und ebenso die Belege und Berichte, die Besucher dort hinterlassen haben. Bis dahin nimmt sie von jedem Besucher zehn solcher Dateien am Tag an.

Der amerikanische Haushalt, aus einem eigenen Startwert, ist in Dollar: ein Girokonto, ein Sparkonto, zwei Kreditkarten mit dem größten Teil der Ausgaben, ein 401(k), ein Roth IRA, ein Auto mit seinem Kredit, ein Studienkredit. Summen wie das Nettovermögen und die Budgets erscheinen in Euro, wie auf jeder Installation.

Die Demo fragt nach keinem zweiten Faktor und zeigt ihre Zugangsdaten auf ihrem eigenen Anmeldebildschirm:

> Einloggen mit Benutzername demo / Passwort balance

Die Einstellungen, die den Rechner betreffen und nicht die Daten, sind dort verschwommen überdeckt und mit **Im Demo nicht verfügbar** markiert: Bankverbindungen und Abgleich, der Gehaltszyklus, Krypto-Wallets, Benachrichtigungen und ihre Kanäle, App-Sperre, API-Schlüssel, Geräte und Sitzungen, der Assistent, System, externe Dienste, der Reverse-Proxy und das Aktivitätsprotokoll. Unter der Unschärfe verweigert die Demo alles, was nach außen reichen oder den Rechner verändern würde: Die Routen für System und Abgleich gibt es dort gar nicht, und wer einen Kanal, eine Wallet, ein Modell oder einen Bericht per Mail hinzufügt, bekommt „nicht gefunden“.

### Was der Demo-Modus an deiner eigenen Installation ändert {#what-it-changes-on-your-own-installation}

Beide Kopien lesen dieselbe Einstellung, doch als Demo verhält sich nur der Prozess der Demo selbst. Deine Installation importiert Kontoauszüge, und nachdem du geändert hast, ob ein Konto dein eigenes ist, laufen die Erkennung von Umbuchungen und die Kategorisierungs-Engine neu – wie bei ausgeschaltetem Demo-Modus. In der Demo selbst wird der Import im letzten Schritt abgelehnt: Die Vorschau und der Prüfschritt funktionieren, und der letzte Schritt antwortet, dass der Import im Demo-Modus nicht verfügbar ist.

### Die Anzeige in der Kopfzeile {#the-pill-in-the-header}

Die Kopfzeile zeigt immer nur eine Statusanzeige, in fester Reihenfolge – zuerst offline, dann ein verfügbares Update, dann **Demo**. Fährst du mit der Maus über die Anzeige Demo, erscheint ihre Erklärung:

> Das Dashboard zeigt generierte Beispieldaten, nicht deine echten Finanzen.

Ob diese Anzeige erscheint, entscheidet das Dashboard, das du offen hast, nicht die Einstellung. Sie steht auf dem Demo-Dashboard und nicht auf deinem eigenen, auch wenn daneben eine Demo läuft: Über deinen echten Zahlen wäre ihre Erklärung falsch.

Steht eine andere Anzeige an ihrer Stelle, sagen dir drei Dinge trotzdem, auf welchem Dashboard du bist. Die Demo antwortet auf **Port 3001**, dein eigenes Dashboard auf Port 3000. Der Anmeldebildschirm der Demo zeigt ihre Zugangsdaten. Und auf der Demo sind die oben genannten Einstellungen für den Rechner verschwommen überdeckt.

## Beträge verbergen {#cover-amounts}

Die vier Punkte neben dem Design-Schalter in der Kopfzeile und **Beträge verbergen** in der Palette sind derselbe Schalter: für den Moment, in dem dir jemand über die Schulter schaut. Jeder Betrag auf jedem Bildschirm behält sein Symbol oder seine Einheit, und seine Ziffern werden durch vier Punkte ersetzt – immer vier, egal wie groß die Zahl ist, sodass nichts verrät, wie groß sie war, und sich nichts auf der Seite verschiebt: *€ 12.480,15* wird zu *€ ••••*, *2,1 Monate* zu *•••• Monate*, eine Punktzahl von höchstens 100 zu *••••/100*. Die Ziffern blenden aus, die Punkte blenden ein, und die Zahl behält ihren Platz. Die eigene Erklärung einer Zahl lässt sich weiterhin öffnen und ist genauso verdeckt. Diagramme behalten ihre Form und verlieren ihre Skala – eine Kurve ohne Zahlen zeigt ein Verhältnis, keinen Betrag, und genau diese Grenze solltest du kennen, bevor du einen Screenshot für harmlos hältst.

Es ist ein Moment, keine Einstellung: Er hält, während du in diesem Tab zwischen Bildschirmen wechselst, und nach einem Neuladen oder in einem neuen Tab sind die Zahlen wieder zu sehen. Nichts wird gespeichert, und auf dem Handy gibt es den Schalter noch nicht.

## Wie es weitergeht {#where-to-go-next}

- Zum ersten Einrichten: [Einrichten](../getting-started.md).
- Eine Zahl, die anders ist als erwartet: [Wenn eine Zahl anders ist als erwartet](../figure-not-right.md).
- Eine Fehlermeldung auf dem Bildschirm: [Wenn Balance einen Fehler zeigt](../errors.md).
