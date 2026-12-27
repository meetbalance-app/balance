<!-- help
group: accounts
order: 15
summary: Balance kann nur lesen, eine Bankverbindung hält so lange, wie die Bank sie gewährt, und das Erneuern kostet eine Anmeldung. Was du tust, bevor sie abläuft, und was danach.
keywords: Bank, Bankverbindung, verknüpfen, verbinden, Zustimmung, Berechtigung, Ablauf, läuft ab, 90 Tage, erneut verbinden, erneuern, PSD2, nur lesen, trennen, Abgleich, neu laden
-->

# Deine Banken

Eine Bank zu verknüpfen ist der einzige Teil von Balance, an dem jemand anderes beteiligt ist – und damit der einzige Teil mit Regeln, die Balance nicht selbst bestimmt. Die zwei, auf die es ankommt: **Balance kann nur lesen**, und **die Berechtigung läuft ab**.

## Balance kann niemals Geld bewegen {#balance-can-never-move-money}

:::figure what-a-bank-link-can-and-cannot-do

Die Verbindung kann nur lesen – so ist sie gebaut, und mehr erlaubt die Lizenz auch nicht. Balance kann deine Bank nach Konten, Salden und Umsätzen fragen. Es kann keine Zahlung ausführen, keine Lastschrift einrichten und bei deiner Bank nichts ändern. Dafür gibt es keinen Bildschirm, weil es die Möglichkeit dazu gar nicht gibt.

Das ist in beide Richtungen gut zu wissen: Dein Geld ist über diese App nicht erreichbar – und ein Fehler in der App kommt genauso wenig daran.

## Nicht in Europa? {#not-in-europe}

Die Bankverbindungen auf dieser Seite laufen über Enable Banking, für Banken im Europäischen Wirtschaftsraum und im Vereinigten Königreich. Welchen Weg eine Installation anbietet, entscheidet ihr Land (**Einstellungen → Land und Zeitzone**). In den USA und Kanada ist es SimpleFIN Bridge, mit deinem eigenen Abo und Setup-Token: siehe [SimpleFIN Bridge (USA und Kanada)](../simplefin.md). Überall sonst [importierst du deine Kontoauszüge](../importing.md).

## Eine Bank verknüpfen {#link-a-bank}

Den Dialog dafür öffnest du mit **Konto verknüpfen** im Konten-Panel, das du über das Menü in der Kopfzeile erreichst. Sein Untertitel sagt, woher die Liste der Banken kommt:

> Land und Bank über Enable Banking wählen

Es gibt drei Entscheidungen, in der Reihenfolge, in der der Dialog danach fragt.

### Privat oder geschäftlich {#personal-or-business}

**Kontotyp** kommt zuerst, weil er bestimmt, welche Banken dir angeboten werden: Die Liste darunter wird in dem Moment neu geladen, in dem du umschaltest, gefiltert nach dem Typ, den du gewählt hast. Er geht außerdem mit der Anfrage an deine Bank, und dort entscheidet er, welche Konten dir gezeigt werden. Wählst du falsch, kann die Verknüpfung gelingen, ohne dass ein Konto dahintersteht:

> Wähle „Geschäftlich“ für Unternehmenskonten oder falls nach der Verknüpfung keine Konten angezeigt werden.

**Persönliches** ist voreingestellt, und das ist richtig für ein gewöhnliches Giro- oder Sparkonto auf deinen eigenen Namen. Schließt du den Dialog und öffnest ihn erneut, steht der Kontotyp wieder auf **Persönliches**, das Suchfeld ist leer und die gewählte Bank ist weg – das Land aber bleibt, wo du es gelassen hast. Ein kurzer Blick darauf lohnt sich, bevor du eine zweite Bank verknüpfst.

### Land und Bank {#country-and-bank}

**Land** ist eine Liste mit 31 Einträgen: jedes Land des Europäischen Wirtschaftsraums und dazu das Vereinigte Königreich. Voreingestellt ist das Land der Installation, und die Namen sind in der Sprache geschrieben – und sortiert –, in der du Balance liest. Wechselst du das Land, wird eine neue Liste mit Banken geladen.

**Bank** ist diese Liste, mit einem Suchfeld darüber. Darin stehen nur Banken, die Balance lesen kann – eine Bank, die nur Zahlungen anbietet und sonst nichts, taucht nie auf, denn Zahlungen führt diese App nicht aus. Hat das Land keine:

> Keine Banken für dieses Land gefunden.

Gibt es in dem Land zwar Banken, hat deine Suche sie aber alle ausgefiltert, lautet der Text anders:

> Keine Bank passt zum Suchbegriff.

**Verknüpfen** bleibt deaktiviert, bis du eine Bank gewählt hast.

### Übergabe an die Bank {#handed-to-the-bank}

**Verknüpfen** öffnet einen neuen Tab und schickt dich zu deiner eigenen Bank. Ab dort ist alles Sache der Bank: ihre Anmeldung, ihre App oder ihr Kartenleser, ihr Bildschirm, auf dem du bestätigst, welche Konten du freigibst. Balance sieht deine Anmeldedaten nie und fragt auch nie danach. Unterdrückt ein Popup-Blocker den neuen Tab, wird stattdessen der aktuelle verwendet.

Währenddessen wartet der Dialog. Kommst du zurück, ohne fertig zu sein – du hast den Tab geschlossen, die Bank hat die Sitzung beendet, du hast es dir anders überlegt –, gibt er das Warten nach fünf Minuten auf und bleibt offen, damit du neu anfangen kannst.

Lässt sich die Verknüpfung gar nicht erst starten, zeigt der Dialog den Grund an, setzt einen Link in diese Hilfe, wenn es für diesen Fehler einen eigenen Abschnitt gibt, und bietet den Enable Banking Einrichtungsleitfaden an. [Wenn Balance einen Fehler zeigt](../errors.md) behandelt jeden dieser Fälle.

### Was zurückkommt {#what-comes-back}

Die Bank schickt dich zurück auf eine kleine Seite, die meldet, dass die Verknüpfung gelungen ist, und die sich von selbst schließt, wo der Browser das zulässt. Auch der Dialog schließt sich, die Kontenliste wird neu geladen und das Dashboard bestätigt es:

> Konto erfolgreich verknüpft.

**Angekommen ist die Verbindung, nicht die Konten.** Die Verbindung erscheint unter **Bankverbindungen** mit der Zahl der Konten, die sie umfasst, und das ist alles: In der Kontenliste von Balance selbst steht nichts, bis ein Abgleich gelaufen ist. Bei der ersten Verknüpfung sagt der Bereich das ausdrücklich:

> Keine Konten in der Datenbank gefunden. Verknüpfe zuerst ein Konto über Enable Banking und starte dann einen Abgleich.

Der erste Abgleich legt die Konten an und holt ihre Umsätze in einem Durchgang. Wie viel Verlauf er anfordert, stellst du ein – wie, steht weiter unten auf dieser Seite.

Zwei Dinge können trotzdem noch fehlen. Eine Bank kann die Verknüpfung autorisieren und gar keine Konten zurückgeben – Balance zeigt das an der Verbindung an, und meistens liegt es daran, dass diese Konten im Enable Banking-Portal nie aktiviert wurden, denn erreichbar sind nur Konten, die dort verknüpft sind. Und manche Banken geben pro Zustimmung nur ein Konto heraus, sodass du das Ganze für dieselbe Bank mehrmals durchlaufen musst – siehe den Zähler beim Wiederherstellen weiter unten.

Verknüpfst du eine Bank, die du schon hast, stehst du danach nicht mit zwei Verbindungen da. Die ältere Verbindung zu dieser Bank in diesem Land wird zugunsten der neuen geschlossen.

## Eine Verbindung hält, was die Bank gewährt, und nicht länger {#a-link-lasts-90-days-and-no-longer}

Balance fragt jede Bank nach dem längsten Zugriff, den sie gewährt – oft **90 Tage**, bei manchen Banken 180 – und nach 90 Tagen, wenn die Bank nichts dazu sagt. Was sie gibt, entscheidet die Bank, und das Datum, das Balance anzeigt, ist das, was zurückkam, nicht das, was angefragt wurde. Keine Verbindung lässt sich verlängern, ohne dass du dich erneut bei der Bank anmeldest.

Das **Konten-Panel** listet jede Verbindung mit dem Datum, an dem ihr Zugriff endet, und warnt dich, bevor eine abläuft. In den letzten 35 Tagen vor dem Ende wird das Datum in der Zeile markiert, zu der es gehört – die Warnung steht also bei der Verbindung, um die es geht, und nicht in einem Balken über der ganzen Liste.

**Erneuern setzt nichts zurück.** Deine Umsätze, Kategorien, Regeln, Korrekturen und manuellen Konten gehören dir und bleiben, wo sie sind. Erneuert wird nur die Berechtigung, das abzurufen, was als Nächstes kommt – und das kostet eine Anmeldung bei der Bank.

### Erneuern {#renewing}

Öffne das Zeilenmenü bei einem beliebigen Konto unter dieser Bank und wähle **Verknüpfung erneuern**. Du wirst zu deiner eigenen Bank geschickt, meldest dich an wie immer und kommst zurück.

Hat eine Bank mehrere Autorisierungen, erneuert das diejenige, die zuerst endet. Weigert sich die Bank, sagt der Bereich das, mit den eigenen Worten des Anbieters darunter und, wo es einen gibt, einem Link in die Hilfe. Die Bankauswahl öffnet sich nicht; über **Konto verknüpfen** ganz unten im Bereich wählst du die Bank von Hand.

### Wenn sie schon abgelaufen ist {#if-it-has-already-lapsed}

Es geht nichts verloren – der Abgleich hat einfach aufgehört. Das Konto behält alles, was es hatte, und die Verbindung wird als handlungsbedürftig geführt statt als funktionierend.

Im Konten-Panel zeigt die Karte der Bank dann **Wiederherstellung nötig**. Drücke auf der Karte **Wiederherstellen** oder im Zeilenmenü bei einem beliebigen Konto unter dieser Bank **Verknüpfung wiederherstellen**, und du meldest dich wieder bei deiner Bank an, wie beim Erneuern. Sobald die Verbindung wieder steht, füllt der Abgleich die Lücke. Ob sich die Lücke ganz schließt, hängt davon ab, wie weit deine Bank zurückblickt – darum geht es im nächsten Abschnitt.

## Wie weit der erste Abgleich zurückreicht {#how-far-back-the-first-sync-goes}

Der erste Abgleich eines Kontos holt so viel Verlauf, wie deine Bank herauszugeben bereit ist. **Einstellungen → Abgleich & Zuordnung** legt fest, wie viel du anforderst:

| Einstellung | Was abgerufen wird |
|---|---|
| Automatisch | alles, was verfügbar ist – die Voreinstellung |
| Seit 1. Januar | das laufende Jahr |
| Letzte 12 Monate | ein Jahr zurück |
| Letzte 24 Monate | zwei Jahre zurück |
| Eigene (Tage) | eine Anzahl Tage, 30 bis 3650 |

Banken bewahren selten mehr als etwa vierundzwanzig Monate auf, ganz gleich, was du anforderst. Mehr anzufordern, als deine Bank hat, ist kein Fehler; du bekommst, was da ist. Alles, was älter ist, musst du aus einem Kontoauszug importieren – siehe [Einen Kontoauszug importieren](../importing.md). Lehnt deine Bank die älteren Tage ab, zeigt das Konto *einige Umsätze fehlen* – ein Hinweis, keine Benachrichtigung –, bis von dir importierte Kontoauszüge diese Tage abdecken.

## Das Konten-Panel {#accounts-panel}

Im Bereich hinter **Konten** in der Kopfzeile verwaltest du deine Verbindungen im Alltag. Der Bereich öffnet sich als Blatt über der Seite und besteht aus drei Teilen, von oben nach unten.

**Deine Konten, gruppiert und summiert.** Zuerst **Konten** – die Konten deiner Banken –, darunter **Manuelle Konten**, jede Gruppe mit ihrer eigenen Zwischensumme, und darüber ein **Gesamtsaldo** über beide. Jeder Betrag dort ist in der Basiswährung: Ein Konto in einer anderen Währung wird zu dem Kurs umgerechnet, den Balance zuletzt abgerufen hat, und die Überschrift sagt das auch – dort steht *Gesamtsaldo · n Konten · umgerechnet in die Basiswährung*, statt so zu tun, als wäre die Summe schon immer in einer Währung gewesen. Gibt es für die Währung eines Kontos gar keinen Kurs, zeigen die Summe und die Zwischensumme seiner Gruppe nur einen Strich, und eine Zeile nennt die Währung.

**Deine eigene Reihenfolge.** Innerhalb jeder Gruppe stehen die Konten in der Reihenfolge, die du ihnen gibst. Ziehe ein Konto an seinem Symbol dorthin, wo du es haben willst; mit der Tastatur hebst du das Symbol mit der Leertaste an und verschiebst es mit den Pfeiltasten. Ein Konto bewegt sich nur innerhalb seiner eigenen Gruppe, und jede Verschiebung bietet **Rückgängig** an. Die Reihenfolge wird bei deinen Konten gespeichert und nicht im Browser, sodass ein anderes Gerät dieselbe zeigt. Solange du keines verschoben hast, ist eine Gruppe alphabetisch sortiert. Ein Konto, das du danach hinzufügst, kommt ans Ende seiner Gruppe.

**Bankverbindungen.** Eine Karte pro Bank, nicht pro Verbindung – eine Bank, die du zweimal verknüpft hast, erscheint einmal. Jede Karte zeigt den Namen der Bank, eine Statusanzeige und eine Zeile, die sagt, wie viele Konten verknüpft sind und wie lange die Berechtigung noch gilt. Dieses Datum ist das *früheste* der Konten darunter, sodass eine Karte zwei Wochen anzeigen kann, während eines ihrer Konten noch zwei Monate hat.

In der Statusanzeige steht eines von zwei Wörtern. **Aktiv** heißt: Die Berechtigung ist gültig und der Abgleich funktioniert. **Wiederherstellung nötig** heißt: Mit der Verbindung stimmt etwas nicht – die Bank wollte eine neue Anmeldung, die Berechtigung ist abgelaufen oder die Bank hat die Verbindung autorisiert und nichts zurückgegeben.

**Konto verknüpfen** ganz unten öffnet den Dialog, der oben auf dieser Seite beschrieben ist. Gibt es noch keine Verbindungen, sagt der Bereich stattdessen:

> Keine aktiven Verbindungen. Klicke auf 'Konto verknüpfen', um deine Bank zu verbinden.

### Die Kontentabelle unter einer Bankkarte {#the-account-table-under-a-bank-card}

Vier Spalten, und bei zweien davon lohnt es sich, genau hinzusehen.

| Spalte | Was sie sagt |
|---|---|
| **Konto** | der Name, den **du** ihm gegeben hast, nicht der Name, den die Bank schickt – benennst du ein Konto hier um, ändert sich nur, was du siehst |
| **Zugriff bis** | das Datum, an dem die Berechtigung für genau dieses Konto endet, oder *kein Enddatum*, wenn die Bank keines gesetzt hat |
| **letzter Abgleich** | wann zuletzt Umsätze dafür angekommen sind |

**nie** in der letzten Spalte ist ein Zustand, keine leere Stelle. Es heißt, dass noch kein Abgleich etwas für dieses Konto abgerufen hat – normal am Tag, an dem du es verknüpfst, und eine Nachfrage wert, wenn es eine Woche später noch dort steht.

### Die drei Punkte in einer Zeile {#row-menu}

Das Menü trägt die Überschrift **Optionen für dieses Konto** und enthält **Verknüpfung erneuern**, **Trennen** und ganz unten in kleiner Schrift die interne ID des Kontos – die ID steht dort für den Fall, dass etwas schiefgegangen ist und du sagen musst, *welches* Konto es ist, und sie ist mit Absicht keine Überschrift.

**Verknüpfung erneuern** schickt dich zur Bank, damit du dich neu anmeldest – das ist derselbe Vorgang wie das Erneuern. Was es nicht ist: ein Abgleich. Es erneuert die Berechtigung, und die Umsätze kommen mit dem nächsten Abgleich danach.

### Wiederherstellung nötig, und der Zähler daneben {#restore-needed-and-the-counter-beside-it}

Haben Konten ihre Verbindung verloren, bekommt der Abschnitt einen eigenen Block: eine Überschrift, die sagt, wie viele, darunter der Satz, der erklärt, warum es mehr als einen Anlauf brauchen kann, und eine Schaltfläche **Alle 3 wiederherstellen**. Gezählt werden nur Konten, hinter denen keine Verbindung mehr steht, drei stillstehende Konten zeigen also 3; eine Karte mit **Wiederherstellung nötig**, deren Verbindung noch besteht, zählt nicht mit. In der Karte einer einzelnen Bank ist die Schaltfläche grau und heißt **Wiederherstellen**: eine Bank nach der anderen, und der Block darüber ist die Aktion für alle.

Manche Banken geben pro Berechtigung nur ein Konto heraus, und dann wird das Wiederherstellen zu einer Abfolge statt zu einem einzigen Schritt. Der Bereich sagt das, wo es passiert:

> Einige Banken erlauben nur die Auswahl eines Kontos pro Zustimmung. Wiederhole die Wiederherstellung, bis der Zähler 0 erreicht.

### Wenn die Bank die Verbindung autorisiert und nichts zurückgeschickt hat {#if-the-bank-authorised-the-link-and-sent-nothing-back}

Dafür gibt es eine Ursache, die häufiger ist als jede andere, und der Bereich nennt sie: Ein Konto muss im Enable Banking-Portal aktiviert sein, bevor Balance es sehen kann, und zwar unter **Activate by linking accounts**. Nur dort verknüpfte Konten sind überhaupt erreichbar. Ist das schon erledigt, rät der Bereich selbst dazu, die Verbindung zu trennen und neu zu verknüpfen und zu prüfen, ob du die Kontofreigabe während der Autorisierung bestätigt hast.

### Auf dem Telefon {#on-a-phone}

Auf dem Telefon gibt es kein Konten-Panel, und dort lässt sich überhaupt keine Bank verknüpfen – der Dialog ist etwas für größere Bildschirme. **Einstellungen → Bankverbindungen** listet auf dem Telefon eine Zeile pro Verbindung mit dem Namen der Bank und ihrem Zustand, und **Trennen** in einer Zeile fragt nach, bevor es etwas tut. **Erneut verbinden** daneben schickt dich zu deiner Bank, um diese Verbindung zu erneuern, wie **Verknüpfung erneuern** auf einem größeren Bildschirm. Was dort fehlt: die IBAN, die Spalte mit dem letzten Abgleich, die Warnung vor dem Ablauf und die Möglichkeit, eine neue Bank zu verbinden.

## Neu laden und zurücksetzen {#setting-sync}

**Zuletzt** auf diesem Bildschirm, im Kontomenü und unter System ist der letzte Abgleich, der gelungen ist – die neueste Runde, die mindestens ein Konto abgerufen hat, gelesen aus dem Eintrag, den der Abgleich selbst schreibt. Deshalb übersteht die Angabe einen Neustart, rückt bei einer fehlgeschlagenen Runde nie vor und bleibt auch nach den dreißig Tagen des Aktivitätsprotokolls stehen, ebenso nachdem eine Bank getrennt wurde. Eine Runde, in der kein einziges Konto abgeglichen werden konnte, während eine Bank verknüpft ist, zählt als fehlgeschlagen. Ist ein Versuch nach dem letzten Erfolg fehlgeschlagen, steht dieser Fehlschlag mit seinem Grund neben dem Datum, bis wieder eine Runde gelingt. Ist eine Bank verknüpft und noch keine Runde gelungen, steht auf diesem Bildschirm *Noch kein Abgleich durchgeführt*; ist keine verknüpft, steht dort *Kein Abgleich geplant – verbinde zuerst eine Bank*, unter System ein Strich, und das Kontomenü nennt keinen Abgleich.

Zwei Schaltflächen an einer Verbindung tun verschiedene Dinge, und eine davon ist so zerstörerisch, dass sie dich vorher warnt.

**Umsätze neu laden** holt ab einem Datum deiner Wahl alles noch einmal. Es ergänzt, was fehlt, und lässt stehen, was schon da ist. Nutze es, wenn du eine Lücke vermutest.

**Vollständiger Reset + Laden** löscht, was die Bank für dieses Konto geschickt hat, und ruft es neu ab:

> Dadurch werden die Umsätze gelöscht, die die Bank für dieses Konto ab dem Startdatum des Neuladens gesendet hat, und erneut abgerufen. Importierte Kontoauszüge, ältere Einträge und Umsätze, deren Kategorie du manuell festgelegt hast, bleiben erhalten. Zuvor wird eine Kopie der Datenbank erstellt; Notizen, Schlagwörter, Aufteilungen und Belege der gelöschten Umsätze gehen dabei verloren.

Gelöscht werden nur die eigenen Umsätze der Bank ab dem Startdatum: die Tage, nach denen das Neuladen sie erneut fragt. Balance kopiert die Datenbank vorher nach `backups/manual` und löscht nichts, wenn das nicht gelingt. Ältere Kopien werden wie die täglichen Snapshots aufgeräumt; die neueste jeder Art bleibt. Ein Beleg an einem gelöschten Umsatz wird von der Festplatte entfernt. Nutze es, wenn die Daten wirklich falsch sind, nicht wenn sie nur veraltet sind.

:::key Ein normaler Abgleich löscht nie etwas

In Balances eigenen Worten:

> Balance löscht bei einem normalen Abgleich niemals Umsätze.

Ein Abgleich fügt nur hinzu und aktualisiert. Ist ein Umsatz verschwunden, hat ihn etwas anderes entfernt – ein vollständiger Reset, ein Zusammenführen oder ein gelöschtes Konto.

:::

## Trennen und löschen {#unlinking-and-deleting}

**Trennen** beendet die Bankverbindung und behält die Konten samt ihrem Verlauf in Balance. Sie bleiben Bankkonten und werden keine manuellen Konten: Neues kommt nicht mehr an, und bis du diese Bank wieder verknüpfst, kennzeichnet das Konten-Panel sie mit [Wiederherstellung nötig](#restore-needed-and-the-counter-beside-it).

**Es beendet die ganze Verbindung, nicht ein einzelnes Konto.** Eine Bank erteilt eine einzige Berechtigung für alle Konten, die du beim Verknüpfen angehakt hast, und das Trennen gibt diese Berechtigung zurück – also hören alle zusammen auf, abgeglichen zu werden. Derselbe Eintrag steht auch im Drei-Punkte-Menü einer einzelnen Kontozeile im Konten-Panel; dort trägt das Menü die Überschrift **Optionen für dieses Konto**, und der Eintrag wirkt trotzdem auf die ganze Verbindung.

Es fragt vorher nach und nennt, was wegfällt: die Verbindung und jedes Konto darunter, mit dem Namen, den du ihm gegeben hast. Abbrechen ändert nichts.

**Konto löschen** entfernt das Konto und seine Umsätze. Balance sagt dir, was das kostet, bevor du bestätigst – es nennt das Konto und wie viele Umsätze mit ihm verschwinden.

**Verbergen** ist der Schritt, den du rückgängig machen kannst, und er funktioniert bei einem verknüpften Konto genauso wie bei einem manuellen. Ein verborgenes Konto verschwindet vom Dashboard, aus den Summen und aus den Listen und behält alles: seine Umsätze, seinen Verlauf und – bei einem verknüpften Konto – die Verbindung, die es im Hintergrund weiter abgleicht. Es bleibt verborgen, bis du es selbst zurückholst: Das Konten-Panel zeigt **verborgene Konten** mit einer Zahl und einem Schalter, und jede Zeile dort hat **Wiederherstellen**. Ein Abgleich holt ein verborgenes Konto nie zurück.

## Wenn gar keine Bankverbindung angeboten wird {#if-a-bank-link-is-not-offered-at-all}

Bietet der Dialog nichts zum Verknüpfen an, ist Enable Banking auf diesem Rechner noch nicht eingerichtet: Es braucht die Einträge aus der [Konfigurationsreferenz](../../self-hosting/configuration.md) und ein Zertifikat, das auf diesem Rechner hochgeladen ist. Eine Installation ohne Bankverbindung ist trotzdem ein vollständiges Balance: Lege deine Konten von Hand an und importiere deine Kontoauszüge.
