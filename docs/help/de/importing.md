<!-- help
group: transactions
order: 20
summary: Welche Dateien Balance liest, wovor dich die Vorprüfung schützt und was mit einem Umsatz passiert, den du schon hattest.
keywords: import, importieren, kontoauszug, csv, pdf, ing, abn amro, ics, kreditkarte, camt.053, mt940, vorprüfung, vorabprüfung, preflight, duplikat, nicht angehakt, ältere historie, hochladen, einfügen, tabelle, tabellenkalkulation, beleg, belege, ocr
-->

# Einen Kontoauszug importieren

Deine Bank bewahrt nur einen Teil deiner Historie auf – oft zwei Jahre –, und eine Bankverbindung reicht nur so weit zurück, wie deine Bank es zulässt. Mit einer Kontoauszugsdatei holst du dir den Rest.

## Was Balance liest {#what-balance-reads}

Der Importdialog nimmt sechs Arten von Dateien an:

> Lade einen Kontoauszug zur Vorabprüfung hoch: einen ING-CSV-Export, ein ABN-AMRO-PDF, eine CAMT.053-XML-Datei, eine MT940-Datei, eine OFX- oder QFX-Datei oder ein anderes CSV-Format einer Bank mit einer Datums- und einer Betragsspalte.

Die Liste stimmt, nur fehlt eine Art darin: eine Kreditkartenabrechnung von ICS (International Card Services) als PDF. Balance erkennt das Format am Inhalt der Datei, nicht an ihrem Namen. Eine Datei anderer Art, etwa eine Excel-Arbeitsmappe, bleibt mit einem Satz, der das sagt, in der Liste und wird nicht gelesen.

Das CSV einer anderen Bank wird anhand seiner Spaltenüberschriften gelesen. Eine Datums- und eine Betragsspalte reichen aus, oder zwei Betragsspalten, hinaus und herein (Paid out und Paid in, Debit und Credit); eine Soll/Haben-Spalte liefert das Vorzeichen, und Name, Gegenkonto, Beschreibung und Währung füllen den Rest; ohne Währung gilt die des Kontos. Fehlen einem CSV diese beiden Spalten, lehnt Balance es ab, statt zu raten, und eine Zeile, deren Datum oder Betrag sich nicht lesen lässt, wird übersprungen und in der Vorprüfung genannt.

Ein Betrag, der sich auf zwei Arten lesen lässt, wird genauso übersprungen. In der Datei einer anderen Bank kann *1.234* gut tausend bedeuten oder eins Komma zwei drei vier, und Balance entscheidet das nicht für dich. In einem Kontoauszug der ING und einem ABN-AMRO-PDF ist der Punkt immer ein Tausendertrennzeichen, dort ist *1.234* also gut tausend, und eine Zeile, deren Betrag einen Dezimalpunkt hat, wird übersprungen und genannt. Eine Zahl, die ein Scan falsch gedruckt hat, wird gelesen, wie sie dasteht, und nie durch eine Vermutung repariert.

Ein Datum wie *09/10/2026* lässt sich auf zwei Arten lesen. Ein Tag über 12 in irgendeinem Datum der Datei entscheidet es; sonst fragt die Vorprüfung, mit der Antwort des Landes deiner Installation vorgewählt, oder ohne Vorwahl, wo das Land das Jahr zuerst schreibt:

> Welches kommt in den Daten dieser Datei zuerst, der Tag oder der Monat?

Aus einer Kreditkartenabrechnung von ICS übernimmt Balance beide Datumsangaben einer Zeile: den Tag, an dem du bezahlt hast, und den Tag, an dem ICS gebucht hat. Ein Kauf in einer anderen Währung zählt in der eigenen Währung der Karte, so wie ICS ihn gebucht hat; der Betrag in der Fremdwährung und der Kurs bleiben in seiner Beschreibung, und Balance rechnet nichts um. Die Abrechnung nennt keine IBAN der Karte, nur deine ICS-Kundennummer, und an dieser Nummer erkennt Balance die Karte: Ein Konto, das sie im Feld *Kontonummer* trägt, bekommt jede Abrechnung von selbst. Lege dieses Konto bei der ersten Abrechnung mit **Neues manuelles Konto erstellen** an; die Nummer ist dann schon eingetragen. Bei einer Karte, die du früher unter einer anderen Nummer angelegt hast, fragt die Vorprüfung jedes Mal wieder.

Eine OFX- oder QFX-Datei, den Download, den die meisten Banken außerhalb Europas anbieten (manchmal unter dem Namen Quicken), erkennt Balance Zeile für Zeile an der Kennung, die die Bank jeder Buchung gibt: Ein Monat, den du zweimal herunterlädst, landet nur einmal, auch wenn die Namen darin anders geschrieben sind.

Mehrere Dateien auf einmal sind kein Problem; jede wird für sich geprüft.

**Oder füge die Zeilen ein.** Unter der Ablagefläche öffnet *Oder füge Zeilen von der Website deiner Bank oder aus einer Tabelle ein* ein Feld für Zeilen, die du kopiert statt gespeichert hast. Eine Tabelle auf der Webseite einer Bank und ein Bereich in einer Tabellenkalkulation werden beide mit einem Tabulator zwischen den Zellen kopiert, und Balance liest die Zeilen anhand ihrer Spaltenüberschriften, genau wie bei einer Datei: Kopiere die Überschriftenzeile mit, denn Balance sucht nach einer Datums- und einer Betragsspalte, und Zeilen ohne Überschriften lehnt es ab, statt zu raten. Danach behandelt Balance sie wie jede andere Datei – dieselbe Vorprüfung, das Konto, das du wählst, wenn die Zeilen keines nennen, und derselbe Weg, den Import wieder zurückzunehmen.

:::note Es gibt einen zweiten Importweg, und der liegt nicht in der App

Das Backend nimmt über seine API außerdem ein generisches CSV, CAMT.053 und MT940 an, in einem Schritt und **ohne Vorprüfung** – ein Aufruf, den du selbst an diesen Rechner schickst, ohne Bildschirm. Alles Weitere auf dieser Seite betrifft den Dialog.

:::

## Die Vorprüfung {#the-pre-flight-review}

Nichts wird geschrieben, bevor du es sagst. Balance liest die Datei, ordnet sie anhand der IBAN darin einem deiner Konten zu und zeigt dir jede gefundene Zeile mit einem Häkchen daneben. Nur angehakte Zeilen werden importiert.

:::figure what-the-review-leaves-unticked

Eine Art von Zeile kommt **ohne Häkchen an und bleibt so**; zwei weitere kommen ohne Häkchen an, aus Gründen, über die du dich hinwegsetzen kannst. Wenn du weißt, welche welche ist, sparst du dir einen Abend.

### Bereits in deinem Kontobuch {#already-in-your-ledger}

Balance merkt sich jede importierte Zeile an der Zeile selbst – am Text, wie er in der Datei stand, mit Konto, Datum und Betrag –, nicht an dem, was es daraus gemacht hat. Ein Kontoauszug, den du schon einmal importiert hast, wird deshalb Zeile für Zeile wiedererkannt, selbst wenn Balance inzwischen gelernt hat, Namen besser zu lesen, und jede Zeile anders aussieht. So eine Zeile ist mit *Bereits importiert* markiert, ihr Häkchen ist ausgegraut, und der Kopf der Datei zählt sie. Hier gibt es nichts zu entscheiden: Dieselbe Zeile wird nicht zweimal geschrieben.

### Sieht aus wie einer, den du schon hast {#looks-like-one-you-already-have}

Balance hat unter den Umsätzen, die schon auf diesem Konto stehen, eine Übereinstimmung gefunden. Die Zeile ist als *Mögliches Duplikat* markiert, und die Anhaltspunkte sind einen Klick entfernt: die Rohzeilen, die Balance gelesen hat, und welche Felder übereinstimmten. Setzt du das Häkchen wieder, wird die Zeile importiert und sofort als Duplikat des Umsatzes ausgeblendet, den du schon hattest; zurückholen kannst du sie jederzeit.

### Innerhalb einer Historie, die du schon abgeglichen hast {#inside-history-you-already-synced}

Balance nimmt den ersten und den letzten Tag, den deine Bankverbindung für dieses Konto geliefert hat, und behandelt alles dazwischen als bereits abgedeckt. Zeilen, die du selbst eingegeben oder importiert hast, zählen nicht mit; ein Konto, das nie mit einer Bank verbunden war, hat daher keinen solchen Zeitraum:

> PSD2-Abdeckung beginnt am {date} — {count} Umsätze fallen in dieses Fenster und sind standardmäßig deaktiviert.

Von den beiden Netzen fängt dieses mehr, und es ist das nützlichere: Eine Datei und eine API beschreiben dieselbe Zahlung nicht immer gleich, sodass eine Zeile ein echtes Duplikat sein kann, ohne wie eines auszusehen – und der Datumsregel ist egal, wie sie aussieht.

Du kannst alles wieder anhaken. Balance sagt das selbst:

> Aktiviere sie manuell, wenn du sie trotzdem importieren möchtest.

## Was die Prüfung dir sagt {#what-the-review-tells-you}

**Über die ganze Datei**, einmal, in der Zusammenfassung über ihren Zeilen:

- *Ob die Zeilen aufgehen.* Eine PDF von ABN AMRO und eine Kreditkartenabrechnung von ICS drucken ihre eigenen Summen, und Balance gleicht die Zeilen damit ab: *Die Zeilen addieren sich zu den Totalen des Kontoauszugs*, mit den Beträgen aus und ein. Gehen sie nicht auf, nennt die Zusammenfassung jede Zahl, die nicht stimmt – die Summe aus, die Summe ein oder den neuen Saldo –, und um wie viel: Dann fehlt eine Zeile, oder sie wurde falsch gelesen. Der Import ist trotzdem möglich, aber prüfe vorher die Datei.
- *Ein Jahr, das die Datei nicht nennt.* Manche Auszüge drucken nur Tag und Monat. Balance nimmt dann das Jahr an und nennt es: *Balance hat 2025 angenommen; prüfe die Daten.*
- *Was ein Scan nicht hergab.* Eine gescannte PDF liest Balance per OCR, ebenso die gescannten Seiten einer PDF, die nur zum Teil gescannt ist. Die Zusammenfassung nennt eine Seite, auf der nichts zu lesen war, und die Seiten, die nicht mehr gelesen wurden, weil Balance pro Datei nur eine begrenzte Zahl gescannter Seiten liest: Umsätze darauf fehlen in der Liste. Sie sagt auch, wenn sich aus dem Kopf des Auszugs keine Summen lesen ließen, sodass die Zeilen nicht damit abgeglichen wurden.

**Über eine Zeile.** Eine Zeile nennt das Feld, das Balance nicht sicher lesen konnte – *Zu prüfen: Datum*, *Eingang oder Ausgang* oder *Beschreibung*. **Zu prüfen** über den Zeilen zeigt nur diese Zeilen, und ein Klick auf eine Zeile zeigt, was Balance aus der Datei gelesen hat, und einen Satz zu jedem Zweifel: das Jahr einer Kartenzahlung, Eingang oder Ausgang aus der Beschreibung gelesen, eine unbekannte Art der Buchung, ein Umsatz über mehrere Zeilen.

**Das Konto.** Das Konto, dessen IBAN die Datei trägt, steht oben in der Liste, unter *Stimmt mit der IBAN in dieser Datei überein*. Wählst du eines mit einer anderen IBAN, warnt die Prüfung: *Die Datei gehört zu einer anderen IBAN*.

**Bevor ein mögliches Duplikat hineingeht.** Ein *Mögliches Duplikat* oder eine Zeile innerhalb einer Historie, die du schon abgeglichen hast, geht nicht ohne Frage hinein, wenn du ihr Häkchen wieder setzt:

> Möchtest du {count} mögliche Duplikate importieren?

**Trotzdem importieren** importiert sie alle, und Balance blendet jede aus, die es als Kopie eines Umsatzes erkennt, den du schon hattest. **Nur die anderen importieren** lässt sie weg, und **Zurück** führt zur Prüfung zurück. Sind einige Zeilen mögliche Duplikate und die übrigen schon importiert, sagt die Zusammenfassung das: *Dieser Kontoauszug scheint schon auf diesem Konto zu stehen.* Waren alle schon einmal importiert, sagt das stattdessen ihre Anzahl.

## Erst importieren oder erst abgleichen {#import-first-or-sync-first}

Beide Reihenfolgen funktionieren. Jede Zeile, die ankommt, ob aus einer Datei oder von deiner Bank, wird mit dem verglichen, was das Konto schon enthält. Eine Zeile, die wahrscheinlich ein Umsatz ist, den du aus einer anderen Quelle schon hast, wird trotzdem geschrieben, aber sofort als dessen Duplikat ausgeblendet, und der Import oder der Abgleich sagt dir, wie viele es waren. **Mögliche doppelte Umsätze → Ausgeblendete Duplikate** listet sie auf; zurückholen kannst du jeden davon jederzeit. Hat ein Import welche versteckt, öffnet **Unter Versteckt anzeigen** im Feld, das den Import meldet, diese Liste nur mit den Zeilen dieses Imports.

Zwei Kaffee in derselben Bäckerei am selben Tag bleiben zwei Zeilen: Zeilen, die zusammen ankommen, werden nie miteinander verglichen, und jeder Umsatz, den du schon hattest, kann nur für eine einzige ankommende Zeile stehen. Lassen die Buchungsdaten mehr als eine Paarung zu, nimmt Balance die, bei der die meisten Zeilen ein Gegenstück finden, und davon die, bei der die Daten jedes Paares am nächsten beieinanderliegen; die Markierungen *Mögliches Duplikat* in der Prüfung sind genau diese Paare.

## Wenn das Konto nicht erkannt wird {#when-the-account-is-not-recognised}

Passt die IBAN in der Datei zu keinem deiner Konten, sagt Balance das, statt zu raten:

> Konto nicht automatisch verknüpft

Dann wählst du. **Mit einem bestehenden Konto verknüpfen** ordnet die Datei einem Konto zu, das du schon hast – das Richtige, wenn der Kontoauszug von einer Bank stammt, die du von Hand angelegt hast. **Neues manuelles Konto erstellen** legt aus der Datei ein neues an und gibt ihm den Namen, den du eintippst. So oder so landen die Zeilen auf dem Konto, für das du dich entschieden hast, und die Vorprüfung läuft für dieses Konto noch einmal, sodass sich *Bereits importiert* und *Mögliches Duplikat* auf genau dieses Konto beziehen.

Steht in der Datei überhaupt keine IBAN, wie bei einer Kreditkartenabrechnung von ICS, fragt **Neues manuelles Konto erstellen** zusätzlich nach einer Nummer: der, unter der du das Konto kennst, mindestens acht Zeichen. Die nächste Abrechnung eines solchen Kontos kommt über **Mit einem bestehenden Konto verknüpfen** dorthin. Eine Abrechnung von ICS oder eine OFX-Datei ist die Ausnahme: Im Feld *Kontonummer* steht schon ihre Nummer, bei einer Karte ist als Kontoart *Kreditkarte* gewählt, und jede spätere Datei mit dieser Nummer landet von selbst auf diesem Konto.

## Während die Dateien importiert werden {#import-in-flight}

Beim Importieren gehen alle Dateien auf einmal an Balance, und Balance importiert sie selbst: Schließ den Dialog, lade neu oder geh woandershin – der Import läuft weiter. Wie weit er ist und wie er gelaufen ist, steht in der [Aktivitätszeile](../what-balance-does.md#activity-row) im Kontomenü, das Ergebnis jeder Datei einen Tag lang. Lässt sich eine Datei nicht importieren, hört der Import dort auf, und die Liste der Zeile nennt die Datei und den Grund, auch nach dem Neuladen.

## Nach dem Import {#after-the-import}

Der Import lässt die Engine über das laufen, was er geschrieben hat. Zuerst werden Umbuchungen zwischen deinen eigenen Konten erkannt, sodass eine importierte Umbuchung auf dein eigenes Sparkonto als solche gilt und nicht als Ausgabe zählt; dann werden die neuen Zeilen eingeordnet wie jede abgeglichene Zeile: von selbst, wo Balance sicher ist, als Frage unter **Fragen**, wo nicht. Zeilen, die du schon hattest, werden nicht neu eingeordnet, außer der anderen Hälfte einer Umbuchung, die der Import erkannt hat; **Neu sortieren** unter **Einstellungen → Ablage** lässt die Engine über deine ganze Historie laufen.

Prüfe danach die Zahlen für die Monate, die du gerade aufgefüllt hast. Unter [Kategorien und Regeln](../categories-and-rules.md) steht, wie du das Neue einsortierst, und unter [Geld zwischen deinen eigenen Konten bewegen](../moving-money.md), was zu tun ist, wenn die neuen Monate Umbuchungen enthalten.

Eine Kreditkartenabrechnung von ICS nennt außerdem die IBAN, auf die du an ICS zahlst. Hat die Karte, auf die sie importiert wurde, noch keine Ausgleichs-IBAN, bietet dir das Feld, das den Import meldet, sie in einer eigenen Zeile an: Drücke **Als Ausgleichs-IBAN verwenden**, um sie einzutragen; lässt du sie stehen, wird nichts eingetragen. Was die Ausgleichs-IBAN bewirkt, steht unter [Kreditkarten](../credit-cards.md).

### Einen Import zurücknehmen {#undo-an-import}

Falsche Datei oder falsches Konto? Das Panel, das den Import meldet, endet mit **Diesen Import rückgängig machen**: Die Zeilen des Imports werden ausgeblendet, nicht gelöscht, und der Hinweis sagt, was passiert ist – *312 von 318 Zeilen verborgen; 6 Zeilen, an denen du seither gearbeitet hast, wurden behalten*. **Rückgängig** in der Meldungsleiste holt sie zurück; später tut das **Mögliche doppelte Umsätze → Ausgeblendete Duplikate**.

Eine Zeile bleibt auch stehen, wenn ein späterer Abgleich oder Import denselben Umsatz gebracht und seine eigene Kopie dahinter ausgeblendet hat: Würde deine auch ausgeblendet, verschwände der Umsatz ganz aus Balance, deshalb zählt der Hinweis sie bei den behaltenen Zeilen mit. Und importierst du dieselbe Datei nach dem Rückgängigmachen noch einmal, kommen ihre Zeilen durch dieselbe Prüfung zurück wie jede andere Zeile, sodass ein Umsatz, den deine Bank inzwischen geschickt hat, nicht zweimal auftaucht. Das Panel zählt sie als importiert, und **Diesen Import rückgängig machen** nimmt sie wieder weg.

## Der Beleg-Posteingang, der kein Import ist {#setting-receipt}

Eine Kontoauszugsdatei erzeugt Umsätze. Ein Beleg tut das nicht – er hängt sich an einen Umsatz, der schon da ist. Dieselbe Geste, die umgekehrte Richtung, und es lohnt sich zu wissen, was von beidem du gerade tust, bevor du eine Datei hineinziehst.

**Einstellungen → Belege** ist der Ort für das Papier:

> Lade Belege hoch und gleiche ab, was nicht automatisch zugeordnet wurde.

Nichts hier drin legt einen Umsatz an, ändert ihn oder löscht ihn. Ein Beleg ist eine Datei, die an einem Umsatz hängt, und ein Beleg, den du nie zuordnest, verändert nirgends eine Zahl.

### Einen Beleg hinzufügen {#getting-one-in}

Ziehe Dateien auf die Karte, drücke **Dateien auswählen** oder drücke **Kamera**, womit sich auf einem Handy die Kamera öffnet. Bei einem Umsatz, den du schon geöffnet hast, hängt **Datei hochladen** in seinem Panel direkt eine Datei an – dieser Weg umgeht den Posteingang ganz, weil das Ziel schon feststeht.

> png, jpg, webp, heic/heif und pdf · mehrere gleichzeitig · bis zu 10 MB pro Datei

**10 MB** ist die Obergrenze pro Datei, geprüft im Browser und noch einmal vom Backend. Der Browser misst die Größe der Datei, die du ausgewählt hast, bevor er ein Foto für den Upload verkleinert – ein Kamerafoto mit 12 MB wird also abgelehnt, statt erst komprimiert und dann angenommen zu werden.

### Was Balance mit einem Beleg macht {#what-balance-does-with-one}

Das Lesen passiert hier, auf diesem Rechner. Balance lässt OCR über die Datei laufen, holt einen Betrag und ein Datum heraus und sucht dann den Umsatz, zu dem der Beleg gehört:

> Beleg hochgeladen. OCR verarbeitet ihn im Hintergrund.

Von sich aus verknüpft Balance nur, wenn die Antwort nicht zweifelhaft ist:

- eine Ausgabe, deren Betrag auf **zwei Cent** genau übereinstimmt, in der Währung des Belegs, wenn er eine zeigt (€ oder EUR, $ oder USD),
- ein Buchungsdatum innerhalb von **drei Tagen** vor oder nach dem Datum des Belegs,
- und dann entweder genau ein Umsatz am Datum des Belegs selbst oder genau einer im ganzen Zeitfenster.

Gibt es zwei plausible Kandidaten, verknüpft es keinen von beiden. Umbuchungen zwischen deinen eigenen Konten und Zeilen, die schon als Duplikate ausgeblendet sind, kommen nie als Kandidaten in Frage.

Wenn kein Datum gelesen werden konnte, umfasst das Zeitfenster stattdessen alles, was in den **letzten 120 Tagen** gebucht wurde. Das lässt selten genau einen Kandidaten übrig – meistens wartet der Beleg also auf dich.

Ein Beleg ist dann in einem von vier Zuständen: *in Verarbeitung*, solange OCR läuft, *zugeordnet*, sobald er angehängt ist, *nicht zugeordnet*, wenn nichts Eindeutiges gefunden wurde, und *ocr fehlgeschlagen*, wenn die Datei gar nicht gelesen werden konnte. Nur der erste und der letzte werden auf der Zeile angezeigt – die Liste besteht aus nicht zugeordneten Belegen, dort sagt dieser Zustand also nichts.

Zugeordnete Belege verschwinden aus dem Posteingang und erscheinen beim Umsatz unter **Anhänge**; was auf diesem Bildschirm bleibt, ist das, was noch eine Entscheidung von dir braucht. Sobald die Liste länger als ein Bildschirm ist, sagt dir eine Zahl oben, wie viele auf dich warten.

### Einen Beleg von Hand zuordnen {#matching-one-by-hand}

Jeder Beleg ist eine Zeile – die Datei, der Betrag, den OCR gelesen hat, sein Datum, seine Größe. Öffnest du einen, zeigt er eine Auswahlliste mit Kandidaten: die Umsätze, deren Betrag zu dem passt, was OCR gelesen hat, auf dieselben zwei Cent genau, genommen aus deinen fünfhundert neuesten Zeilen, ohne Umbuchungen zwischen deinen eigenen Konten:

> Nur Umsätze im Bereich von 2 Cent um diesen Betrag. Du kannst in der Liste suchen.

Wenn keiner davon passt, sagt die Liste das, statt sich auf nichts zu verengen:

> Keine exakte Betragsübereinstimmung gefunden; letzte Umsätze werden als Fallback angezeigt.

In dieser Liste gibt es ein Suchfeld für den Fall, dass die richtige Zeile nicht weit oben steht. Wähle eine aus, drücke **Zuordnen**, und der Beleg ist angehängt.

Über der Liste nennt Balance auch die anderen Beträge, die es auf dem Beleg gelesen hat, als kleine Chips hinter dem Satz, der sagt, worauf die Zuordnung beruht. Der Prozentwert neben jedem Betrag ist die Bewertung dieser Lesart, gemessen an der besten von ihnen, und keine Wahrscheinlichkeit dafür, dass der Betrag stimmt – er ist eine Lesehilfe für dich, kein zweiter Zuordnungsversuch. Die beste Lesart selbst wird dort nicht wiederholt: Das ist der Betrag auf der Zeile.

**OCR erneut ausführen** erscheint bei den Belegen im Zustand *nicht zugeordnet* und *ocr fehlgeschlagen*, sobald der erste Durchlauf fertig ist. Es liest dieselbe gespeicherte Datei noch einmal mit derselben Texterkennung. Es lohnt sich also, nachdem du die OCR-Programme weiter unten installiert hast oder nachdem ein Update das Lesen von Belegen verändert hat – nicht als zweiter Würfelwurf bei einer Datei, die sich nicht verändert hat. Ein Foto, das du inzwischen zugeschnitten oder gerade gerückt hast, musst du neu hochladen.

**Löschen** wird in jedem Zustand angeboten, und es ist endgültig:

> Die Datei wird vom Server entfernt, das lässt sich nicht rückgängig machen.

Das ist wörtlich gemeint: Die gespeicherte Datei wird zusammen mit ihrem Eintrag von der Festplatte entfernt, nicht nur ausgeblendet. Ein Beleg am falschen Umsatz ist etwas anderes: **Trennen** im Panel des Umsatzes schickt ihn zurück in diesen Posteingang.

### Wenn die OCR-Programme nicht installiert sind {#when-the-ocr-programs-are-not-installed}

Zum Lesen eines Belegs braucht es zwei Programme auf dem Host: Tesseract für den Text und einen PDF-Seitenrenderer für PDFs. Der Abschnitt prüft, ob beide da sind. Wenn ja, sagt er das in einer unauffälligen Zeile am Fuß der Karte, mit ihren Versionen; fehlt eines davon, meldet er sich deutlich:

> Der OCR-Laufzeit fehlen erforderliche Abhängigkeiten.

Er nennt, welches Programm fehlt, und zeigt den Befehl, der beide installiert: `make setup-system-deps`.

Ohne Tesseract kommt jeder Beleg als *ocr fehlgeschlagen* an, ohne gelesenen Betrag und ohne Datum; ohne den PDF-Renderer trifft das nur die PDFs. Hochladen und Zuordnen von Hand funktionieren die ganze Zeit weiter – der Posteingang wird dann zu Handarbeit statt zu einem Automatismus.

### Wo die Dateien liegen {#where-the-files-live}

Die Dateien bleiben auf diesem Rechner; kein Teil eines Belegs wird irgendwohin geschickt. Und sie stecken nicht im nächtlichen Snapshot der Datenbank – unter [Backups](../backups.md) steht, was eine Wiederherstellung zurückbringt und was nicht.
