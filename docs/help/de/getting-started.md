<!-- help
group: accounts
order: 1
summary: Verknüpfe eine Bank, lass den Abgleich laufen und korrigiere dann, was nicht passt. Fast alles lässt sich hinterher reparieren.
keywords: erste Schritte, Einrichtung, einrichten, erster Start, Reihenfolge, Import, Kontoauszug, neu sortieren, neu zuordnen, Abgleich, Land, Basiswährung, SimpleFIN
-->

# Einrichten

Ganz neu in der App? [Was Balance mit deinem Geld macht](../what-balance-does.md) ist die Landkarte: was von selbst ankommt, was Balance daraus errechnet und die wenigen Dinge, die nur du ihm sagen kannst.

Du musst das nicht beim ersten Mal richtig hinbekommen. Fast alles in Balance lässt sich hinterher mit einer einzigen Schaltfläche reparieren, deshalb lautet der ehrliche Rat: Fang einfach an, schau dir an, was dabei herauskommt, und korrigiere es.

Bei einer frischen Installation begleitet dich die Willkommenskarte auf deinem Board durch den Einstieg. Der erste Schritt dort ist eine Wahl – **Bank verbinden** oder **Datei importieren** –, und in beiden Fällen erscheint dein Board nach dem dritten Schritt. Der vierte – deinen Monat einstellen, damit die Prognose am Zahltag beginnt – kann warten, bis du dieses Board gesehen hast: Du findest ihn unter **Einstellungen → Gehaltszyklus**, und die Karte schließt du mit ×, wann immer du willst.

:::key Die Kurzfassung

1. Verknüpfe deine Banken und lass den Abgleich laufen.
2. Ergänze alles, was die Banken nicht kennen – ein Sparkonto woanders, einen Broker, dein Haus, deine Hypothek.
3. **Importiere ältere Kontoauszüge, wann immer du willst**, vor dem ersten Abgleich oder danach.
4. Alles andere, was falsch aussieht: Drück auf **Neu sortieren** unter Einstellungen → Ablage.

:::

## Land und Zeitzone {#setting-region}

Der erste Bildschirm einer neuen Installation fragt, wo sie steht. Das **Land** bestimmt, wie Datumsangaben und Zahlen geschrieben werden – Sep 30, 2026 und 1,842.50 in den Vereinigten Staaten, 30. Sept. 2026 und 1.842,50 in Deutschland, ein Monat immer mit seinem Namen – und mit welchem Tag eine Woche beginnt; die Sprache, in der du liest, wählt die Wörter, Monatsnamen eingeschlossen, außer dein Browser kennt diese Sprache in diesem Land nicht (Deutsch in den Vereinigten Staaten): Dann folgen auch die Monatsnamen dem Land. Es bestimmt außerdem, welche Bankanbindung angeboten wird (Enable Banking in Europa und im Vereinigten Königreich; [SimpleFIN Bridge](../simplefin.md) in den Vereinigten Staaten und Kanada; überall sonst der Import eines Kontoauszugs), mit welchem Preisindex Einblicke die Inflation herausrechnet, in welcher Währung ein neues Konto beginnt und ob Balances zehn Regeln für niederländische Kontoauszüge da sind (nicht in den Vereinigten Staaten und Kanada). Die **Zeitzone** ist die Uhr jedes Tages und Monats in Balance und von allem, was es zu festen Zeiten tut.

Beides lässt sich später unter **Einstellungen → Land und Zeitzone** ändern, und eine Änderung gilt sofort, ohne Neustart. Eine Installation von vor dieser Einstellung gilt als die Niederlande mit der Uhr von Amsterdam und sieht genau so aus wie vorher.

Nach der **Basiswährung**, der Währung, in der jede Summe steht, fragt der erste Bildschirm nicht: Sie folgt dem Land und ist die dritte Zeile unter **Einstellungen → Land und Zeitzone**, wo sie sich ändern lässt, bis das erste Konto, der erste Vermögenswert, die erste Buchung oder das erste Budget ankommt – siehe [Basiswährung](../glossary.md#g-base-currency).

## 1 · Verknüpfe deine Banken {#1-link-your-banks}

Nutze **Konto verknüpfen** im Konten-Panel auf dem Dashboard und folge den Seiten deiner Bank. Balance kann nur lesen; Geld bewegen kann es nie. In den USA und Kanada verknüpfst du deine Banken stattdessen über **Einstellungen → SimpleFIN Bridge** – siehe [SimpleFIN Bridge (USA und Kanada)](../simplefin.md); wo keine Bankverbindung hinreicht, importierst du deine Kontoauszüge (Schritt 3).

Der erste Abgleich holt so viel Historie, wie deine Bank herausgibt. Beim ersten Mal kann das eine Weile dauern, und die App sagt dir dann, dass sie noch arbeitet, statt so auszusehen, als hinge sie fest.

Verknüpfe alle deine Banken, bevor du Zeit in Korrekturen steckst. Nicht weil die Reihenfolge für die Daten eine Rolle spielt – jedes Konto holt seine eigene Historie, wann immer du es verknüpfst –, sondern weil eine Überweisung zwischen zwei deiner eigenen Konten erst dann als Umbuchung erkannt werden kann, wenn beide Seiten da sind. Korrekturen, die du vorher machst, musst du womöglich noch einmal machen.

## 2 · Ergänze, was die Banken nicht melden {#2-add-what-the-banks-do-not-report}

Alles, was du besitzt oder schuldest und wovon Balance von keiner Bank erfährt, trägst du selbst ein:

- **Ein Spar- oder Brokerkonto woanders** – wird über das Konten-Panel auf dem Dashboard hinzugefügt. Siehe [Broker und Anlagen](../brokers-and-investments.md).
- **Anlagen** – Einstellungen → Vermögen & Schulden, in derselben Liste wie dein Vermögen und deine Schulden.
- **Ein Haus, ein Auto, eine Hypothek, ein Kredit** – Einstellungen → Vermögen & Schulden. Siehe [Ein Haus, ein Auto, eine Hypothek, ein Kredit](../property-and-debt.md).
- **Das Verrechnungskonto einer Kreditkarte** – auf der Karte selbst. Siehe [Kreditkarten](../credit-cards.md).

Ein Konto, das du hier hinzufügst, wirkt in dem Moment, in dem du es speicherst: Geld, das du darauf überwiesen hast, zählt nicht mehr als Ausgabe, weil es jetzt an einen Ort geht, der dir gehört, statt deinen Haushalt zu verlassen.

## 3 · Ältere Kontoauszüge {#3-older-statements}

Deine Bank hält nur eine begrenzte Historie vor; eine Kontoauszugsdatei bringt den Rest, und die Reihenfolge ist egal. Ob zuerst der Abgleich mit der Bank läuft oder zuerst die Datei kommt: Jede Zeile, die ankommt, wird mit dem verglichen, was das Konto schon enthält. Eine Zeile, die wahrscheinlich ein Umsatz ist, den du schon hast, wird sofort als dessen Duplikat ausgeblendet (nicht gelöscht), und der Import oder der Abgleich sagt dir, wie viele es waren. Zwei Zahlungen, die sich wirklich gleichen, etwa zwei Kaffees beim selben Bäcker am selben Tag, bleiben zwei Zeilen. [Einen Kontoauszug importieren](../importing.md) erklärt den Rest.

## 4 · Wenn etwas falsch aussieht {#4-when-something-looks-wrong}

Die meisten „Diese Zahl stimmt nicht“-Momente laufen auf dasselbe hinaus: Etwas stimmte, als eine Zahl berechnet wurde, und seitdem hat sich etwas geändert.

**Drück auf Neu sortieren.** Die Schaltfläche findest du unter **Einstellungen → Ablage**. Neu sortieren liest noch einmal ein, was du entschieden hast, trainiert das Modell neu und lässt erst die Erkennung von Umbuchungen und dann die Kategorisierung erneut über deine gesamte Historie laufen – so werden Überweisungen auf ein Konto, das du gerade hinzugefügt hast, erkannt, und Regeln, die du gerade geschrieben hast, gelten auch für alte Umsätze. Zweimal drücken ändert nichts, du musst also nicht vorsichtig damit sein.

Drück darauf, nachdem du:

- ein Konto von Hand hinzugefügt hast,
- ein Konto als dein eigenes markiert oder diese Markierung wieder entfernt hast,
- eine Kategorisierungsregel geschrieben oder geändert hast.

Wenn eine Zahl danach immer noch falsch aussieht, geh zu [Wenn eine Zahl anders ist als erwartet](../figure-not-right.md) – dort stehen die fünf Ursachen in der Reihenfolge, in der sie tatsächlich vorkommen, und du kannst bei der ersten aufhören, die passt.

## Was du zuerst tun solltest, wenn du eine kurze Liste willst {#what-to-do-first-if-you-want-a-short-list}

1. Verbinde deine Banken.
2. Warte den ersten Abgleich ab.
3. Trag deine manuellen Konten, deine Anlagen, dein Haus und deine Hypothek ein.
4. Gib bei jeder Kreditkarte das Konto an, von dem sie bezahlt wird.
5. Drück auf **Neu sortieren**.
6. Wenn du dann noch ältere Kontoauszüge übernehmen willst, importiere sie.

Und wenn du mit dem Einrichten fertig bist, lies einmal [Backups](../backups.md). Das Backup läuft von selbst, aber für eine vollständige Wiederherstellung brauchst du zwei Dateien, die das nächtliche Backup nicht enthält – und das willst du nicht erst in dem Moment herausfinden, in dem du sie brauchst.
