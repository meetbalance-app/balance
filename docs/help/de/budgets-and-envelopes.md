<!-- help
group: planning
order: 20
summary: Gib jedem Euro auf deinen Konten eine Aufgabe. Was ein Ziel bedeutet, was in den nächsten Monat übergeht und was die Umschlagseite mit einer Zahlung macht, die noch nicht passiert ist.
keywords: Budget, Budgets, Umschlag, Umschläge, zuweisen, Bereit zum Zuweisen, Übertrag, übertragen, im Minus, Überschuss, Ziel, Median, geplant, anstehende Zahlungen
-->

# Budgets und Umschläge

Ein Umschlag ist eine Kategorie, für die du diesen Monat Geld zurückgelegt hast. Die Idee ist alt, und mehr steckt nicht dahinter: Entscheide, wohin die Einnahmen dieses Monats gehen, *bevor* du sie ausgibst, und schau dann darauf, was in jedem Umschlag übrig ist, statt auf einen einzigen großen Saldo.

Jeder Euro, der hereinkommt, bekommt einen Umschlag. Was du ausgibst, geht aus diesem Umschlag ab, und was übrig bleibt, wandert in den nächsten Monat.

Diese Seite sagt das jetzt mit eigener Stimme. Früher stand es hier als Zitat, weil der Bildschirm den Satz unter seinem Titel trug; der Eigentümer des Projekts hat den Untertitel auf den Bildschirmen Hilfe, Berichte und Umschläge am 12. September 2026 gestrichen, und deshalb gehört `>` — das `docs/help/` für Text reserviert, den die App selbst zeigt — nicht mehr davor.

Was der Satz nicht sagt, trägt das Ganze: Was übrig bleibt, verschwindet nicht, und niemand muss etwas tun, damit es weiterwandert. **Der Saldo wird einfach übertragen**, Monat für Monat, so wie der Saldo eines Kontos.

## Bereit zum Zuweisen {#ready-to-assign}

<!-- fig: ready_to_assign.v3 -->

Die Karte oben auf dem Bildschirm zeigt, was du noch zu verteilen hast, und ihr Chip sagt, wie der Monat steht, schon bevor du die Zahl liest: *im Saldo*, *{n} Umschläge im Minus*, *zu viel verteilt* oder *warte auf Gehalt*. Unter der Zahl erklärt ein Satz diesen Zustand in Worten, und darunter zeigt eine Anzeige, wie viel vom Geld auf deinen Konten schon in Umschlägen steckt.

Die Zahl ist **was auf deinen Konten liegt, minus was deine Umschläge enthalten**. Sonst steckt nichts darin, und ein Euro ist immer an genau einem Ort. Eine Zahlung, die deine Bank noch nicht gebucht hat, ist hier schon von deinen Konten abgezogen, so wie sie in ihrem Umschlag schon ausgegeben ist. Eine, die noch zu einem anderen der hier gezählten Konten unterwegs ist, auch die Rückzahlung einer Karte, verschiebt nichts.

**Ein Umschlag, der ins Minus gerutscht ist, ist das Einzige, was sie auslässt.** Was diesem Umschlag fehlt, hat dein Konto schon verlassen, und es mitzuzählen hieße, dir dasselbe Geld zweimal anzubieten: Der Topf würde um genau das *steigen*, was du zu viel ausgegeben hast, und wenn du es zuweist, gibst du einen Euro an zwei Stellen aus, während jede Summe weiterhin aufgeht. Deshalb wird es beiseitegelassen, und die Karte sagt in einer Zeile unter dem Satz, wie viel es ist — *29 € ist im Minus und wird nicht gezählt*. Diese Zeile erscheint nur, wenn etwas im Minus ist, und dann gehen die drei Zahlen vor deinen Augen auf: Was noch zuzuweisen ist, plus was die Umschläge enthalten, plus was ihnen fehlt, ergibt, was auf deinen Konten liegt.

Die Zahl hat einen Stichtag, und der Bildschirm wählt den, der zu dem Monat passt, den du gerade ansiehst. Im laufenden Monat ist das genau jetzt. In einem Monat, der vorbei ist, oder einem, der noch vor dir liegt, ist es der letzte Tag dieses Monats — denn Geld, das nach Ende August ankam, war im August nicht da, und eine Zahl unter einer August-Überschrift darf es nicht anbieten.

Das macht die Zahl über die Monate hinweg ehrlich, statt dass sie alle dreißig Tage bei null anfängt. Wer im März zu viel ausgibt, spürt das im April, und genau so erlebt es ein Haushalt auch.

Ein Monat, der noch vor dir liegt, zählt das Monatsbudget jedes Umschlags dort als zugewiesen, so wie seine Zeile es zeigt, bis du etwas anderes zuweist, und trägt es in den Monat danach weiter. Deshalb sinkt die Zahl von Monat zu Monat, je weiter du vorausblätterst: Zwei Monate voraus stecken zwei Monatsbudgets in den Umschlägen, während das Gehalt, das sie bezahlt, noch nicht angekommen ist.

**Bereit zum Zuweisen auf null ist das Ziel**, keine Warnung. Es bedeutet, dass jeder Euro eine Aufgabe hat. Ein negativer Topf bedeutet, dass du mehr versprochen hast, als du hast.

**Welche Kategorien auf der Umschlagseite stehen.** Jede Kategorie mit einem Monatsbudget und jede ohne eines, die diesen Monat trotzdem ein Umschlag ist: Sie enthält Geld, du hast ihr diesen Monat Geld zugewiesen, oder sie trägt ein Ziel. Eine Kategorie, deren Budget du auf ihre Unterkategorie verschoben hast, behält ihre Zeile mit *Budgetiert* auf null, solange sie etwas enthält, damit das Geld auffindbar bleibt; sobald sie leer ist, hat sie diesen Monat keine Zeile mehr. Eine archivierte Kategorie und eine, die du beiseitegelegt hast, sind nie Zeilen, egal was ihre alten Zeilen sagen. **Wenn du einen Umschlag archivierst, in dem noch Geld liegt, geht dieses Geld zurück an Bereit zum Zuweisen** — der Archivdialog nennt den Betrag, bevor du bestätigst, und *Rückgängig* holt den Umschlag samt Saldo zurück.

## Umschläge füllen {#setting-envelopes}

<!-- fig: budget_board.v1 -->

Die Umschlagseite ist ein eigener Bildschirm: **Umschläge**, in der oberen Leiste neben Einblicke. Früher lag sie in den Einstellungen, also dort, wo man etwas einmal einrichtet — dies aber ist ein Bildschirm, zu dem du zurückkommst, an dem Tag, an dem sich das Geld bewegt. Bis September 2026 hieß dieser Bildschirm *Budgets*, und so hieß auch die Karte auf dem Dashboard — zwei verschiedene Dinge unter einem Wort. Die Karte hat den Namen behalten.

**In der Leiste über der Liste bewegt sich das Geld.** Eine Zeile: der Umschlag, was du mit ihm tun willst, der Betrag, eine optionale Notiz und Anwenden. Das Verb trägt die Richtung, deshalb tippst du nie ein Minus:

**Zuweisen** · **Zurückfordern** · **Verschieben zu**

*Zuweisen* legt den Betrag in diesen Umschlag. *Zurückfordern* gibt ihn an Bereit zum Zuweisen zurück. *Verschieben zu* öffnet eine zweite Auswahl und schickt ihn in einen anderen Umschlag. Jede der drei Aktionen lässt sich über die Leiste, die danach erscheint, rückgängig machen, und deshalb fragt keine von ihnen vorher nach. **Die Leiste gibt es auch in einem vergangenen Monat.** Blättere zurück zum August, ändere einen Betrag, und die Änderung wirkt sich auf jeden Monat danach aus — die Rückgängig-Leiste sagt das, und mehr Warnung gibt es nicht, denn eine Korrektur ist nicht gefährlich. Sie reicht nur weiter, als du vielleicht erwartest.

**Oder lass Balance sie für dich füllen.** *Automatisch zuweisen*, rechts über der Liste, bietet acht Wege an, und jede Zeile trägt den Betrag, den sie tatsächlich bewegen würde. Fünf davon entscheiden, wie viel ein Umschlag bekommen soll:

**Zu ihrem Ziel** · **Wie letzten Monat** · **Durchschnittlich zugewiesen** · **Durchschnittlich ausgegeben** · **Was letzten Monat ausgegeben wurde**

Die beiden Durchschnitte schauen ein Jahr zurück und lassen den laufenden Monat aus. Sie beantworten verschiedene Fragen: *zugewiesen* ist, was du hineinlegen wolltest, *ausgegeben* ist, was tatsächlich hinausging — und über ein Jahr gehen die beiden genau bei den Umschlägen auseinander, bei denen es darauf ankommt: denen, in denen eine Saison steckt.

**Zu ihrem Ziel** tut mehr, als der Name sagt, und zwar mit Absicht: Es macht den Monat fertig. Zuerst gleicht es jeden Umschlag aus, der im Minus ist, dann füllt es das Ziel vollständig, und dann deckt es, was von einer bereits anstehenden Zahlung die ersten beiden Schritte noch nicht bezahlt haben. Das sind drei verschiedene Ansprüche an denselben Umschlag, nicht drei Lesarten eines einzigen, und deshalb addieren sie sich: Ein Umschlag, dem 29 € fehlen *und* der nächste Woche 210 € schuldet, braucht beides. Vorher maß es nur den Abstand zum Ziel, sodass du es drücken, den Topf leeren und trotzdem noch auf eine rote Zeile schauen konntest.

Unter einem Strich, weil sie in die andere Richtung gehen, stehen drei, die Geld zurückgeben — der engste zuerst:

**Nimm zurück, was über dem Ziel liegt** gibt nur zurück, was ein Umschlag über das hinaus enthält, was er verlangt hat, und lässt einen Umschlag ohne Ziel ganz in Ruhe: Er hat nie einen Betrag genannt, also gibt es keine Linie, über der er liegen könnte. **Alles zurück zu Zum Zuweisen bereit** macht die Zuweisungen dieses Monats rückgängig und lässt stehen, was aus dem letzten Monat übertragen wurde. **Leere jede Umschlag** geht weiter und nimmt auch diesen übertragenen Saldo mit, sodass jeder Umschlag bei null landet.

Keiner der acht Wege weist mehr zu, als noch zu verteilen ist; wenn der Topf eine Zeile nicht decken kann, sagt diese Zeile das, statt einen Betrag zu versprechen, den der Monat nicht bezahlen kann. Hake vorher einige Umschläge an, und dieselben acht laufen nur über diese.

**Eine Zeile sagt, was noch kommt.** Wo Balance eine wiederkehrende Zahlung erkannt hat — die Energierechnung, eine Versicherungsprämie, ein Abo — und die nächste in diesem Monat noch von deinem Konto abgeht, sagt die Zeile des Umschlags das neben seinem Namen: *210 € geplant*. Sie setzt die Zahlung mit dem Betrag an, den [Frei verfügbar](../safe-to-spend.md) für sie zurücklegt, und nach derselben Regel: Sie zählt eine Zahlung, die später in diesem Monat erwartet wird, und auch eine, deren erwarteter Tag schon da oder vorbei ist, solange sie bei deiner Bank noch nicht erschienen ist, weder gebucht noch vorgemerkt. Bis dahin ist sie nicht passiert, also bleibt sie geplant. Warnfarbe bekommt dieser Hinweis nur, wenn der Umschlag die Zahlung nicht decken kann, denn eine Zahlung, für die du das Geld hast, ist keine Neuigkeit.

**Und der Umschlag selbst nennt diese Zahlungen.** Öffne ihn, und jede erwartete Zahlung steht in derselben Liste wie die Ausgaben, an dem Tag, an dem sie fällig wird, markiert mit *· geplant* und dezenter dargestellt — weil sie noch nicht passiert ist. Eine Spalte, von oben nach unten gelesen, beantwortet beides: was mit diesem Umschlag passiert ist und was noch passieren wird.

Die geplante Zahlung wird **nicht** von dem abgezogen, was der Umschlag enthält. Das Geld hat dein Konto noch nicht verlassen, also zeigt ein Umschlag mit 90 € darin 90 € und sagt dazu, dass 210 € kommen. Sie hier abzuziehen und noch einmal, wenn sie tatsächlich gebucht wird, hieße, denselben Euro zweimal auszugeben. Du siehst beide Zahlen in der Zeile und ziehst den Schluss selbst — und *Zu ihrem Ziel* deckt sie für dich.

**Der Umschlag rechnet die Summe aus, einmal.** Öffne ihn, und eine Zeile oben in der rechten Spalte sagt, wo der Monat landet, wenn jede geplante Zahlung gebucht wird: *Erwartet bis zum Ende von September — 90 €*, mit den beiden Posten darunter, *verfügbar 300 € − 210 € geplant*. Die Zahl kann negativ sein, und dann ist sie der Fehlbetrag. Ein Umschlag ohne geplante Zahlung zeigt keine solche Zeile: Die Zahl ist eine Addition von Zahlungen, die Balance erkannt hat, nie eine Vermutung darüber, wie der Rest des Monats verlaufen wird, und wo es nichts zu addieren gibt, gibt es nichts zu sagen. Die Benachrichtigung, dass eine Kategorie *auf Kurs für …% des Budgets* ist, liest dieselbe Summe — siehe [Benachrichtigungen](../notifications.md).

Diese Zeile gibt es immer nur im laufenden Monat. Eine Zahlung, die in einem schon vergangenen Monat geplant war, ist keine Zahlung, und ein Monat, der noch nicht begonnen hat, zeigt nichts.

**Und der Umschlag zeigt seine letzten zwölf Monate.** In derselben Spalte, über dem Ziel, zeichnet eine kleine Linie, was der Umschlag in jedem der zwölf Monate bis zu dem, der gerade auf dem Bildschirm steht, ausgegeben hat — das *Ausgegeben*, das die Umschlagseite für jeden davon zeigt, also mit verrechneten Erstattungen und über den ganzen Zweig gezählt. Darunter stehen die Monate, die sie abdeckt, und ihr niedrigster und höchster Monat. Ein Monat vor deinem ersten Umsatz wird ausgelassen, statt als „nichts ausgegeben“ gezeichnet zu werden, ein Monat, der noch nicht begonnen hat, gehört nicht dazu, und ein Monat, den Balance nicht umrechnen konnte, unterbricht die Linie, statt sie auf null herunterzuziehen. Sie anzusehen ändert nichts auf der Umschlagseite.

**In der Liste darunter liest du den Monat.** Umschläge stehen unter der Gruppe, zu der sie gehören — ihrer übergeordneten Kategorie —, mit dem budgetierten, ausgegebenen und verfügbaren Betrag der Gruppe neben ihrem Namen, und unter der ganzen Liste steht eine Fußzeile mit denselben drei Zahlen für den Monat. Vier Chips schränken sie ein: *Alle*, *Rot*, *Unter Ziel*, *Mit Saldo*. Filtern blendet Zeilen aus, und eine Gruppe, in der nichts übrig bleibt, verschwindet, aber die Anzahl und die Zwischensummen einer Gruppe beschreiben weiterhin die ganze Gruppe, sodass sich das, was eine Überschrift sagt, mit den Chips nie ändert.

Es gibt keine Statusspalte. Ein roter Umschlag **ist** die rote Zahl, und einer, der genau aufgebraucht ist, steht bei 0 € in gedämpfter Schrift — der Zustand steckt in der Zahl, die ihn hat, statt in einem Wort daneben wiederholt zu werden.

**Eine Erstattung kommt in den Umschlag zurück, der bezahlt hat.** Wenn ein Händler dir Geld zurückzahlt, landet es in der Kategorie, unter der dieser Händler geführt wird (siehe [wie Balance lernt](../how-balance-learns.md)), und das *Ausgegeben* des Umschlags rechnet es mit: 200 € hinaus und 12 € zurück sind 188 € ausgegeben, und *Verfügbar* steigt um die 12 €. Die Zeile unter dem Namen des Umschlags sagt, was zurückkam — *12 € zurück*, nach dem, was übertragen wurde, und dem, was geplant ist, gerundet wie jede Summe auf diesem Bildschirm —, aber nur in einem Monat, der eine Erstattung hat. Eine Erstattung ist eine rückgängig gemachte Ausgabe, kein neues Geld: Sie geht nicht an *Bereit zum Zuweisen*, und sie zählt auf der Umschlagseite nicht als Einnahme (eine eigene Kategorie, die echte Einnahmen enthält, sollte unter *Einnahmen* stehen, sonst liest die Umschlagseite ihre Zuflüsse als Erstattungen). Wenn mehr zurückkommt, als hinausging, zeigt *Ausgegeben* ein Minus in normaler Schrift, und der Balken bleibt leer; das ist richtig, und nichts wird markiert. Die Liste auf dem Handy liest dieselben Zahlen.

**Der Umschlag ist der ganze Zweig.** Ein Budget sitzt auf einer Ebene eines Zweigs: Budgetierst du *Lebensmittel*, tragen *Supermarkt* und *Bäckerei* darunter kein eigenes Budget. Der Umschlag von *Lebensmittel* zählt alles, was irgendwo in diesem Zweig gebucht wird — auf *Lebensmittel* selbst, auf *Supermarkt*, auf *Bäckerei* —, sodass eine Zahlung, die die automatische Kategorisierung einer Unterkategorie zuordnet, trotzdem aus dem Umschlag geht, für den du die Obergrenze gesetzt hast. Eine Zahlung, die auf einer Unterkategorie noch aussteht, steht ebenso als *geplant* in diesem Umschlag. Nichts zählt doppelt: Diese Unterkategorien haben keinen Umschlag. Eine Unterkategorie, die du später unter eine budgetierte Kategorie hängst, zählt ab dann mit. Eine budgetierte Unterkategorie unter einer nicht budgetierten übergeordneten Kategorie behält ihren eigenen Umschlag, und was direkt auf diese übergeordnete Kategorie gebucht wird, liegt in keinem Umschlag, weil ihr niemand eine Obergrenze gegeben hat.

<!-- fig: budget_spent.v1 -->
**Das Ausgegeben der Fußzeile** addiert das Ausgegeben aller Umschläge — netto, der ganze Zweig —, und es ist die Zahl, die die Budgets-Karte auf dem Dashboard zeigt. Wie sie berechnet wird, zeigt ein Fenster mit einer Zeile pro Umschlag.

**Was außerhalb der Umschläge ausgegeben wurde, steht in einer Zeile unter der Liste.** Eine Kategorie, die diesen Monat Geld ausgegeben hat, aber in keinem Umschlag liegt — weder in einem eigenen noch in dem einer Kategorie darüber, zu deren Zweig sie gehört —, wird dort gezählt: *4 Kategorien ohne Umschlag · 312 € diesen Monat*. Ein Klick auf die Zeile öffnet die Umsatzliste, gefiltert auf genau diese Kategorien und den angezeigten Monat. Die Zeile rechnet netto, wie *Ausgegeben*: Eine Kategorie, die mindestens so viel zurückbekommen hat, wie sie bezahlt hat, steht nicht darin. Ein unkategorisierter Umsatz auch nicht; nach solchen Umsätzen fragt der Bildschirm **Fragen**. Eine Kategorie, die du beiseitegelegt hast, zählt mit, denn was sie ausgibt, verlässt trotzdem dein Konto. Fehlt für eine Währung der Wechselkurs, nennt die Zeile nur die Anzahl ohne Betrag, und wenn alles, was diesen Monat ausgegeben wurde, in einem Umschlag gelandet ist, gibt es die Zeile gar nicht.

## Von woanders nehmen {#taking-it-from-somewhere-else}

Einem Umschlag fehlt etwas, und ein anderer hat Luft. Geld zwischen den beiden zu verschieben ist ein einziger Vorgang, nicht zwei Korrekturen, die sich zufällig aufheben: Beide Seiten werden zusammen erfasst, sodass ein Monat, auf den du zurückblickst, *das kam von dort* sagt, statt einen Umschlag zu zeigen, der ohne Grund Geld verliert.

**Und du kannst es sehen.** Öffne einen Umschlag, und seine linke Spalte beantwortet eine Frage — was mit diesem Umschlag passiert ist —, mit Ausgaben und Verschiebungen in derselben Liste, in der Reihenfolge, in der sie passiert sind:

| 20. Sept. | Albert Heijn | −62,40 € |
|---|---|---|
| 18. Sept. | 40 € von Lebensmittel · „Urlaub steht vor der Tür“ | +40 € |
| 2. Sept. | Zeeman | −18,95 € |

Eine Verschiebung wird dezenter dargestellt als ein Umsatz, weil sie kein Geld ist, das das Haus verlassen hat — es ist Geld, das nur das Zimmer gewechselt hat. Was aufbewahrt wird, hat keine zeitliche Grenze: Die Spalte zeigt den Monat, den du ansiehst, und wenn du zurückblätterst, den jeweiligen Monat.

**Bereit zum Zuweisen bewegt sich nicht**, solange kein Umschlag die Null überschreitet: Dieselben Euro liegen vorher und nachher in Umschlägen, und eine Verschiebung ist weder eine Einnahme noch eine Zuweisung.

Der Umschlag, aus dem du nimmst, darf ins Minus gehen. Das ist meist genau der Zustand, *von dem aus* du reparierst, und ihn zu verweigern würde den einzigen Ausweg aus einer Überschreitung verschließen. Der Teil unter null geht dann vom Topf ab, und eine Verschiebung in einen Umschlag im Minus erhöht den Topf um das, was sie auffüllt.

Für einen Umschlag, der schon im Minus ist, gibt es einen kürzeren Weg zurück. Die Karte **Bereit zum Zuweisen** nennt ihn unter einer feinen Linie — *Kleidung ist bei −29 €* — und bietet mit einem Klick **Aus Bereit zum Zuweisen decken** an. Das ist eine gewöhnliche Zuweisung: Der Fehlbetrag geht in den Umschlag, und der Topf bleibt, wie er ist — der Fehlbetrag war schon beiseitegelassen, also verschwindet nur die Zeile, dass etwas im Minus ist. Es geschieht sofort, ohne vorher zu fragen, und du nimmst es über die Leiste zurück, die danach erscheint, oder über die Karte selbst, solange du in diesem Monat bleibst.

## Ein Ziel ist, was der Umschlag enthalten soll {#a-target-is-what-the-envelope-should-hold}

Getrennt vom Monatsbetrag kann ein Umschlag ein **Ziel** haben: wie viel *darin liegen* soll, nicht wie viel du jeden Monat dazulegst.

Ein Ziel ist keine Ausgabengrenze, und es ist auch kein Deckel dafür, was ein Umschlag enthalten darf. Es ist eine Aussage darüber, wie voll der Umschlag sein soll, und die Umschlagseite liest es, um eine einzige Frage zu beantworten: Wie viel braucht dieser Umschlag in diesem Monat noch?

### Die acht Arten und warum der Betrag ohne eine davon nichts sagt {#the-eight-kinds-and-why-the-amount-cannot-be-read-without-one}

Der Betrag allein sagt nichts: 600 € bedeuten etwas anderes, wenn du sie jeden Monat zurücklegst, als wenn sie die Höhe sind, auf die der Umschlag immer wieder aufgefüllt wird. Darum hat ein Ziel eine **Art**, und die Reihe der Chips im Umschlagdetail liest sich paarweise — drei Rhythmen, jeder auf zwei Weisen genommen, dann die beiden, die einen Saldo aufbauen.

| Art | was sie verlangt |
|---|---|
| monatlich | X € jeden Monat zugewiesen, egal was schon darin ist |
| aufstocken | der Saldo jeden Monat wieder **auf** X € gebracht |
| wöchentlich | X € pro Woche — ein Monat zählt als 4,35 davon |
| wöchentliche Aufstockung | dieselbe Woche, aufgestockt statt dazugelegt |
| jährlich | ein Saldo von X € bis zu einem Tag, der jedes Jahr wiederkommt |
| Jährlich zurückgelegt | X € über ein Jahr zurückgelegt — ein Zwölftel pro Monat, egal was schon darin ist |
| nach Datum | ein Saldo von X € bis zu einem Datum, verteilt über die Monate, die noch bleiben |
| Saldo | X € ganz ohne Datum; das Detail meldet, wie weit der Umschlag ist |

Setzt du einen Betrag ohne Art, verlangt der Umschlag nichts — die Zeile zeigt einen Strich. Das ist Absicht und keine Lücke: Eine Regel zu erraten, die du nie gewählt hast, würde eine Zahl in die vierte Anzeige setzen, hinter der nichts steht.

### Ein Fälligkeitstag und ein Monat, den du überspringst {#a-day-it-falls-due-and-a-month-you-skip}

Ziele der Art **monatlich** und **aufstocken** können einen **Fälligkeitstag** tragen. Er ändert keine Zahl. Was er tut: Er sagt Automatisch zuweisen, dass dieser Umschlag eine Rechnung ist. Geht beim Verteilen das Geld aus, bevor dieser Umschlag an der Reihe ist, nennt die Meldung ihn beim Namen, statt es dir zu überlassen, ihn selbst zu finden.

**Diesen Monat überspringen** steht unter dem Satz im Zielblock. Das Ziel verlangt dann diesen Monat nichts — es verschwindet ganz aus der vierten Anzeige, aus dem Filter *Unter Ziel* und aus Automatisch zuweisen —, und es fängt von selbst wieder an zu verlangen, wenn der Monat wechselt. Nichts muss wieder eingeschaltet werden. Im selben Monat machst du es mit **Diesen Monat nicht mehr überspringen** rückgängig.

**Es begrenzt nicht mehr, was übertragen wird.** Ein Umschlag mit einem Ziel von 600 €, der den Monat mit 900 € darin beendet, beginnt den nächsten mit 900 €. Früher hat Balance ihn auf 600 € gekürzt und die 300 € an Bereit zum Zuweisen gegeben — eine Entscheidung, die der Monatsabschluss für dich traf; jetzt ist der Saldo einfach, was er ist, und Geld aus einem Umschlag herauszunehmen ist etwas, das du tust, und nicht etwas, das der Kalender tut.

## Was in den nächsten Monat übergeht {#what-carries-into-next-month}

<!-- fig: budget_close.v1 -->
<!-- fig: budget_rollover.v1 -->

**Nichts auf diesem Bildschirm schließt einen Monat ab, und es gibt nichts zu drücken.** Früher gab es eine Fußzeile mit einer Vorschau, einer Auswahl und einer Schaltfläche *September schließen*, und daneben ein *September erneut öffnen* für einen abgeschlossenen Monat. All das ist weg. Was ein Umschlag enthält, wird jedes Mal, wenn der Bildschirm aufgebaut wird, aus deinen eigenen Zahlen berechnet — womit er in den Monat gestartet ist, plus was du hineingelegt hast, minus was hinausging —, sodass sich der Saldo von selbst überträgt und es keinen Moment gibt, in dem er festgeschrieben wird.

**Ein vergangener Monat sagt das, und mehr nicht.** Seine Überschrift lautet *August 2026 · vergangen · 16 Umschläge*, er trägt denselben Chip, den jeder andere Monat in dieser Lage tragen würde, und jeder Teil davon funktioniert weiter: die Leiste und das Menü Automatisch zuweisen. Nirgends auf diesem Bildschirm heißt ein Monat *abgeschlossen*.

**Du kannst ihn trotzdem ändern.** Blättere zurück, korrigiere einen Betrag, und die Änderung wirkt sich auf jeden Monat danach aus — genau das willst du, wenn du einen Kontoauszug von vor drei Monaten einordnest. Ein Budget, das du nicht korrigieren kannst, steht nach einem einzigen vergessenen Umsatz für immer schief.

**Was übrig bleibt, wird übertragen**, vollständig, und das Ziel begrenzt es nicht mehr.

**Was zu viel ausgegeben wurde, nicht.** Ein Umschlag, der den Monat im Minus beendet, beginnt den nächsten bei null, und der Fehlbetrag geht von dem ab, was du noch zuzuweisen hast. Der Monat, in dem es passiert ist, behält sein Rot — schau zurück, und es ist noch da —, aber ein neuer Monat beginnt nicht mit Schulden.

Das ist kein Erlass: Eine Überschreitung ist Geld, das schon von deinem Konto weg ist, und sie muss irgendwo im Plan bezahlt werden. Sie geht vom Topf ab, weil das der ehrliche Ort dafür ist. Bliebe sie stattdessen auf dem Umschlag, würde *Bereit zum Zuweisen* um genau den Betrag wachsen, den du schon ausgegeben hast, und ihn dir noch einmal anbieten.

:::warn Eine Zahl, die Balance nicht umrechnen kann, wird zurückgehalten, nicht geschätzt

Wenn du etwas in einer Währung hältst, für die Balance keinen Wechselkurs hat, zeigen die Summen, die sie einschließen müssten, einen Gedankenstrich statt einer Zahl, und die Karte sagt, warum. Balance setzt nie einfach einen Kurs von eins zu eins an.

Hinter dem Bildschirm ist dieselbe Regel noch strenger. Balance führt einen eigenen buchhalterischen Monatsabschluss, den nichts auf dem Bildschirm zeigt oder auslöst, und dieser Abschluss **schreibt**, im Wortlaut und auf Englisch:

> No rate from USD into EUR; month not closed — closing would carry a 1:1 estimate into next month's opening balance

Eine falsche Zahl auf dem Bildschirm ist beim nächsten Laden korrigiert; eine falsche Zahl, die festgeschrieben wird, wird zum Fundament, auf dem jeder spätere Monat aufbaut. Deshalb verweigert er den Abschluss, und die Salden, die du siehst, werden so oder so aus deinen Umsätzen berechnet.

:::

### Ein offen gebliebener Monat {#a-month-left-open}

Balance schließt jeden Monat am 1. in den eigenen Büchern ab. Bleibt einer offen, nennt ihn eine Zeile unter der Überschrift mit seinem Jahr — *September 2026 ist noch offen* — und sagt, warum. Meist heißt es *Balance schließt ihn von selbst*: Wenige Minuten nach dem nächsten Start von Balance legt sie eine Kopie an, schließt jeden vergangenen Monat ab, der noch offen ist, den ältesten zuerst, und das Dashboard sagt, wie viele. Sie wartet, solange in diesem Monat in einer Währung ohne Wechselkurs ausgegeben wurde — und versucht es erneut, sobald die täglichen Kurse einen bringen — oder wenn keine Kopie angelegt werden konnte; die Zeile sagt, was davon zutrifft. Deine Umschläge und *Bereit zum Zuweisen* bleiben, wie sie waren.

## Wenn Umschläge nicht das Richtige für dich sind {#if-envelopes-are-not-what-you-want}

Du musst sie nicht verwenden. Eine Kategorie kann ein einfaches Monatsbudget tragen, ganz ohne Zuweisen und Übertragen, und das Dashboard zeigt den Fortschritt daran. Umschläge sind die strengere Variante für alle, die jeden Euro zuweisen wollen; nichts anderes in Balance hängt von ihnen ab.

**Wo was zu finden ist.** Früher teilten sich beide einen Namen, und genau das hat am ehesten verwirrt; der Bildschirm heißt jetzt Umschläge, und die Karte heißt weiterhin Budgets.

| | Wo du es öffnest | Was du festlegst | Was übertragen wird |
|---|---|---|---|
| **Umschläge** | **Umschläge** in der Menüleiste oben | Wie viel von dem Geld, das du tatsächlich hast, in jeden Umschlag geht, in diesem Monat | Was in einem Umschlag übrig ist, geht von selbst in den nächsten Monat |
| **Eine monatliche Obergrenze** | Die Karte **Budgets** auf dem Dashboard, ihr `…`-Menü, dann **Set budgets…** (der Dialog heißt **Budgets festlegen**) | Ein Betrag pro Kategorie, der gilt, bis du ihn änderst | Nichts — jeder Monat beginnt mit derselben Obergrenze |

Der Unterschied in einer Zeile: Ein Umschlag teilt Geld auf, das du **hast**, und eine Obergrenze ist eine Zahl, die du **beschlossen** hast. Über eine Obergrenze hinaus kannst du Geld ausgeben, das du nie budgetiert hast; einen Umschlag kannst du nicht mit Geld füllen, das nicht auf deinen Konten liegt.

Sie schließen sich nicht aus, und sie treffen sich an einer Stelle: Die Budgets-Karte liest die Umschlagseite — eine Zeile pro Umschlag, für den laufenden Monat, egal auf welchen Zeitraum das Dashboard eingestellt ist —, sodass Karte und Umschlagseite sich über einen Monat nie uneinig sind. Abweichen kann die Karte von den Kategoriezahlen an anderer Stelle auf dem Dashboard, und darum geht es im Abschnitt *Warum die Karte von den Kategoriezahlen abweichen kann* weiter unten.

Jeder der beiden Bildschirme nennt auch den anderen, direkt neben seiner Zahl. Unter der Summe **Budgetiert** auf der Umschlagseite steht *aus dem Monatsplan · 4.080 €* — ein Link zum Dialog Budgets festlegen, damit du siehst, wovon der Monat ausgegangen ist; unter der Zahl der Karte steht *diesen Monat · Umschläge*, ein Link zur Umschlagseite. Zwei Zahlen über denselben Monat, und jede sagt, wo die andere zu finden ist.

## Die Karte auf dem Dashboard {#card-budget}

<!-- fig: budget_spent.v1 -->

Das Dashboard berichtet über all das in einer Karte, **Budgets**, und die Karte liest die Umschlagseite: eine Zeile pro Umschlag, für den laufenden Monat. Jede Zeile zeigt, was der Umschlag ausgegeben hat, seine Obergrenze — was übertragen wurde plus was du diesen Monat hineingelegt hast, also die Zahl, bis zu der die eigene Anzeige der Umschlagseite läuft — und einen Balken. Das Ausgegeben der Zeile ist das des Umschlags: abzüglich dessen, was zurückkam, und über den ganzen Zweig unter der Kategorie gezählt, genau wie auf der Umschlagseite. Deshalb sind Karte und Umschlagseite sich über einen Monat nie uneinig.

Die Zahl oben ist die Fußzeile der Umschlagseite selbst: das Ausgegeben aller Umschläge zusammen. Wie sie berechnet wird, zeigt ein Fenster mit einer Zeile pro Umschlag. Die Zeile darunter stellt beides nebeneinander: was die Obergrenzen ergeben, und dann entweder, was übrig ist — das Verfügbar aller Umschläge zusammen —, oder um wie viel du darüber liegst. Wenn du eine Währung hältst, für die Balance keinen Wechselkurs hat, hält die Umschlagseite diese beiden Zahlen zurück, und die Karte zeigt den Strich, den sie immer für eine Zahl zeigt, die niemand gemessen hat.

Jeder Umschlag der Umschlagseite steht auf der Karte, auch einer, in dem du nichts ausgegeben hast — seine Obergrenze steckt in der Summe „von … budgetiert“, und sein Balken ist leer. Der Zeitraum oben auf dem Dashboard bewegt diese Karte nicht: Ein Umschlag gehört zu einem Kalendermonat, und die Umschlagseite öffnet die Umschläge eines Monats, wenn du selbst zu diesem Monat gehst. Die Karte zeigt den Monat, den die Umschlagseite beim Öffnen zeigt — diesen hier —, und sagt das unter ihrer Zahl.

### Verbleibend und der Prozentsatz {#remaining-and-the-percentage}

Verbleibend ist das eigene Verfügbar des Umschlags — was übertragen wurde plus was du diesen Monat hineingelegt hast, abzüglich dessen, was er ausgegeben hat —, nie eine Subtraktion, die die Karte selbst durchführt. Oben auf der Karte ist das die Verfügbar-Summe der Umschlagseite; fährst du mit der Maus über eine Zeile, zeigt das Fenster das Verfügbar dieser Zeile, dazu, was in sie zurückkam, wenn etwas zurückkam, und was aus dem letzten Monat übertragen wurde, wenn etwas übertragen wurde. Eine Gruppenzeile und eine Zeile, die einen Aufklappbereich öffnet, zeigen dasselbe Fenster.

Der Prozentsatz im Hover-Fenster ist Ausgegeben geteilt durch Obergrenze. Der Balken einer Zeile sagt es ohne die Zahl: Er wechselt die Farbe bei 90 % der Obergrenze und wird erst rot, wenn die Obergrenze überschritten ist, nie genau auf ihr — Rot ist das eigene Wort der Umschlagseite, ein Verfügbar unter null. Sobald eine Zeile darüber liegt, füllt der Balken seine ganze Spur, und die Farbe wechselt dort, wo die Obergrenze lag, sodass das Rot die Überschreitung im Verhältnis zu dem misst, was du ausgegeben hast — gib das Doppelte der Obergrenze aus, und der halbe Balken ist rot. Ein Umschlag, in den diesen Monat mehr zurückkam, als hinausging, liegt unter null, in normaler Schrift, und sein Balken bleibt leer.

### Eine übergeordnete Kategorie und ihre Unterkategorien {#a-parent-and-its-children}

Eine budgetierte Kategorie mit Unterkategorien hat einen Umschlag und eine Zeile, und das Ausgegeben der Zeile ist der ganze Zweig — die eigenen Umsätze der Kategorie plus die jeder Unterkategorie —, gemessen an dieser einen Obergrenze, wie auf der Umschlagseite. Hat eine Unterkategorie diesen Monat etwas ausgegeben, öffnet ein Klick auf diese Zeile einen Aufklappbereich unter der Karte, der sagt, wohin das Geld innerhalb des Zweigs gegangen ist: eine Zeile pro Unterkategorie mit Ausgaben, eine Zeile für das, was direkt auf die Kategorie gebucht wurde, und eine Zeile *zurück* für das, was in den Umschlag zurückkam. Die drei ergeben zusammen die Zeile — in Euro auf den Cent genau, bis auf einen Cent, wo eine Zahlung umgerechnet werden musste. In einem Monat, in dem alles auf die Kategorie selbst gebucht wurde, ist die Zeile eine gewöhnliche Zeile, und ein Klick darauf stellt die Umsatzliste weiter unten auf dem Dashboard auf diese Kategorie, für den Monat der Karte — diesen —, egal auf welchen Zeitraum das Dashboard eingestellt ist.

Die andere Form ist eine übergeordnete Kategorie ohne Budget, deren Unterkategorien eigene Umschläge tragen. Die Karte zeigt eine Zeile für die Gruppe, die die Umschläge zusammenzählt, und ein Klick darauf öffnet einen Aufklappbereich mit einer Zeile pro Umschlag, jede an ihrer eigenen Obergrenze gemessen — sonst würde eine Unterkategorie bei 380 % ihrer eigenen Obergrenze wie ein ruhiger Anteil der Gruppe aussehen.

Eine Zeile, die keins von beidem ist — ein Umschlag ohne Unterkategorien —, stellt die Umsatzliste weiter unten auf dem Dashboard auf diese Kategorie.

### Wenn es nichts zu zeigen gibt {#when-there-is-nothing-to-show}

Die Karte braucht einen Umschlag, bevor sie etwas zeichnen kann. Hat der Monat keinen — ist gar nichts budgetiert —, lässt sie die Zahl, den Balken und die Liste weg und zeigt eine Zeile und eine Schaltfläche:

> Ohne ein Budget können wir nicht sagen, wann etwas zu viel ist. Beginne mit einer Kategorie — Lebensmittel sind am einfachsten.

Diese Schaltfläche, **Budgets festlegen**, und der Eintrag **Set budgets…** im Kartenmenü öffnen denselben Dialog: ein Monatsbetrag pro Ausgabenkategorie der obersten Ebene, wobei leer oder 0 kein Budget bedeutet. Sein **Vorschlagen** trägt den Vorschlag der Umschlagseite ein, auch für eine Kategorie ohne Budget: den Median dessen, was die Kategorie in den drei Monaten vor diesem ausgegeben hat, so gezählt, wie ihr Umschlag zählt — der ganze Zweig, abzüglich dessen, was zurückkam, und nur die Monate, die Balance ab ihrem ersten Tag gesehen hat — oder, mit einem Ziel, was den Umschlag bis dorthin auffüllt. Ohne Ziel braucht eine Kategorie Ausgaben in zwei dieser Monate; gibt es nichts vorzuschlagen, bleibt die Schaltfläche aus. Der Betrag unter einer Kategorie trägt nur diese eine ein.

Wenn du hier einen Betrag änderst, erreicht das die Monate, die ihm noch folgen. Ein Umschlag für diesen oder einen späteren Monat übernimmt die neue Zahl sofort, solange du auf der Umschlagseite kein Geld hinein- oder herausverschoben hast — sobald du das getan hast, gehört er dir, und der Dialog lässt ihn in Ruhe. Ein Monat, den du schon hinter dir hast, bleibt ebenfalls unberührt: Er ist nicht eingefroren, und du kannst ihn auf der Umschlagseite weiterhin selbst ändern, aber ein fester Betrag, den du heute setzt, wird nicht rückwirkend darübergelegt.

### Warum die Karte von den Kategoriezahlen abweichen kann {#why-the-card-can-differ-from-the-category-figures}

Dieselbe Kategorie im selben Monat kann auf der Budgets-Karte eine Zahl zeigen und im Kategorie-Donut, in der Zahl Ausgaben oder in einem Bericht eine andere. Keine davon ist eine verirrte Zahl — beide werden aus deinen Umsätzen gezählt —, aber ein Umschlag und eine Kategorie zählen nicht dieselben Umsätze.

| Wo sie auseinandergehen | Die Budgets-Karte und die Umschlagseite | Die Kategoriezahlen |
|---|---|---|
| Gezählte Konten | jedes Konto, auch die, die du von Hand führst | Konten, die eine Bank abgleicht, solange sie noch aktiv sind |
| Bargeld, das du auf einem manuellen Konto erfasst hast | darin | nicht darin |
| Eine Erstattung eines Händlers, unter der Kategorie abgelegt | vom Ausgegeben abgezogen — eine rückgängig gemachte Ausgabe | nicht von den Ausgaben abgezogen |
| Eine Unterkategorie unter einer budgetierten Kategorie | in diesem Umschlag — der Umschlag ist der ganze Zweig | ihre eigene Zeile |
| Eine Aufteilung, bei der ein Teil unter einer Kategorie steht, die du aus den Summen ausgeschlossen hast | dieser Teil ausgelassen, die anderen Teile gezählt | die Buchung als Ganzes gezählt oder ausgelassen, je nach der Kategorie, unter der sie abgelegt ist |

Darüber hinaus stimmen sie überein. Beide lassen Umbuchungen zwischen deinen eigenen Konten aus, Zeilen, die als Duplikate ausgeblendet sind, Kategorien, die du aus den Summen ausgeschlossen hast (der Umschlag Teil für Teil, wie die letzte Zeile sagt), und Buchungen, die du einzeln herausgenommen hast; beide rechnen jede Währung um, bevor sie addieren; beide folgen einer Aufteilung in die Kategorie, unter der der jeweilige Teil abgelegt wurde. Und beide beenden den laufenden Monat heute: Eine Buchung mit einem späteren Datum in diesem Monat — eine Abbuchung, die die Bank schon im Voraus gebucht hat, oder eine, die du vorab eingetragen hast — zählt ab ihrem eigenen Tag, auf der Umschlagseite und in der Benachrichtigung zur Budgetüberschreitung ebenso.

Welche Zahl du brauchst, hängt von der Frage ab. **Wie viel ist in diesem Umschlag noch übrig**, und wie viel haben die Umschläge des Monats zusammen ausgegeben, beantworten die Karte und die Umschlagseite — eine einzige Zahl, und die, auf der das Verfügbar des Umschlags und sein Übertrag beide aufbauen. **Wie viel ist unter dieser Überschrift von meinen Konten abgeflossen** beantworten die Kategoriezahlen. [Was hereinkam und was hinausging](../money-in-and-out.md) erklärt die Kontenregel, der sie folgen und der auch der größte Teil des Dashboards folgt.

**Der Budgetblock im Berichtsgenerator liest den Umschlag, nicht die Kategorie.** Sein Budget ist das der Umschlagseite — was übertragen wurde plus was in dem Monat hineinkam, auch in einem Monat, den die Umschlagseite noch nicht geöffnet hat; dort steht das Monatsbudget für das, was hineinkam —, und sein Ist zählt den ganzen Zweig des Umschlags und jeden Teil einer Aufteilung, ohne einen Teil unter einer Kategorie, die du aus den Summen ausgeschlossen hast, wie die Umschlagseite. Ein Unterschied bleibt: Das Ist ist, was hinausging, eine Erstattung wird also nicht davon abgezogen. Es zählt die Daten des Berichts, eine Buchung mit einem Datum nach heute ist im laufenden Monat also noch nicht darin, wie auf der Umschlagseite. Ein Umschlag mit Budget in einem Monat hat dort auch dann seine Zeile, wenn nichts ausgegeben wurde, mit einem Ist von 0.

## Sparziele {#card-goals}

Ein Umschlag ist das Geld dieses Monats für eine Kategorie. Ein Sparziel ist etwas ganz anderes: ein Betrag, den ein Konto *enthalten* soll, ganz ohne Monat darin. Die beiden berühren sich nie. Einen Umschlag zu füllen bewegt kein Ziel, und kein Ziel ist Teil von Bereit zum Zuweisen.

Ein Ziel wird auf **einem Konto** gesetzt — eines pro Konto, nie auf einer Kategorie und nie auf einem Umschlag. Es ist ein Betrag in Euro plus ein optionales Datum, bis zu dem du ihn erreichen willst. Beides setzt du mit **Ziel setzen** in den Einstellungen des Kontos, die du im Kontenbereich aufklappst, bei einem Konto, das als Sparkonto eingestuft ist; sobald das Ziel existiert, öffnet seine Zeile auf dieser Karte denselben kleinen Editor.

Auch ein verknüpftes Konto kann als Sparkonto eingestuft werden, und das lohnt sich aus einem zweiten Grund: Es zählt dann zu deiner Sparsumme und bleibt aus dem ausgabefähigen Saldo heraus. Sein Ziel wird an derselben Stelle gesetzt wie jedes andere — früher galt das nur für Konten, die du von Hand führst, und ein Ziel auf einem verknüpften Konto konnte nur der [Assistent](../copilot.md) setzen.

Der Assistent kann nach wie vor eines setzen, und er ordnet Konten nach dem Namen zu — auch ein Girokonto, das dann auf dieser Karte erscheint wie jedes andere Ziel.

### Woher die Zahlen kommen {#where-the-figures-come-from}

Der gesparte Betrag ist keine Summe aus Umsätzen. Er ist der eigene Saldo des Kontos, in Euro umgerechnet; nichts auf dieser Karte summiert Umsätze oder Überweisungen. Bei einem manuellen Konto ist dieser Saldo die Zahl, die du zuletzt angegeben hast, und bei einem verknüpften die, die die Bank zuletzt gemeldet hat. Umgerechnet wird immer in Euro, weil ein Ziel ein Eurobetrag ist, auch wenn das Konto in einer anderen Währung geführt wird.

Der Fortschritt ist dieser Saldo geteilt durch das Ziel, begrenzt auf 0 % bis 100 %. Er misst, was auf dem Konto liegt, nicht was du eingezahlt hast — Geld, das schon dort lag, als du das Ziel gesetzt hast, zählt voll mit. Die Kopfzahl addiert diese Salden über alle Ziele, bezogen auf heute und nicht auf den Zeitraum, auf den das Dashboard eingestellt ist.

Ein Saldo, den Balance nicht angeben kann — ein Konto in einer Währung ohne Wechselkurs oder eines, dessen Saldo nie festgestellt wurde —, wird zurückgehalten statt geschätzt. Diese Zeile zeigt für ihren Saldo einen Strich, und ihr Ring zeichnet die leere Spur mit einem Strich darin. Auch die gesparte Summe oben auf der Karte wird zum Strich, und der Balken, der sie zeichnet, entfällt: Eine Summe, der eines ihrer Ziele fehlt, ist keine Summe.

Die Zeile eines Ziels auf dieser Karte öffnet einen kleinen Editor: den Zielbetrag, das Zieldatum — das sich auf *Kein Datum* zurücksetzen lässt — und **Ziel löschen**. Speichern schließt ihn ohne Meldung, weil die Zeile selbst das neue Ziel zeigt. Löschen fragt vorher nichts; die Leiste unten bietet ein paar Sekunden lang **Rückgängig** an.

:::figure the-savings-goal-ring

### Was das Zieldatum bewirkt {#what-the-target-date-does}

Es erzwingt nichts. Es liefert zwei Zahlen: wie viele ganze Kalendermonate zwischen diesem Monat und dem Zielmonat liegen — der Tag im Monat zählt nicht —, und was noch fehlt, geteilt durch diese Anzahl; das ist der Betrag pro Monat in der Zeile. Lässt du das Datum leer, fallen beide weg.

Der Monat am Ende einer Zeile ist eines von zwei verschiedenen Dingen: wo dich dein gemessenes Tempo hinbringen würde, oder, wenn es kein Tempo gibt, das Datum, das du gesetzt hast. Ein Wort vor dem Monat sagt, welches von beiden.

### Was „Im Plan“ prüft {#what-on-track-tests}

:::key Die Statusanzeige liest ein Tempo, und das Tempo zählt sowohl deine Korrekturen als auch eingehendes Geld

Balance misst, wie schnell sich ein Konto füllt, aus zwei Quellen: **Korrekturen seines Saldos nach oben, die du selbst vornimmst**, und **Geld, das auf dem Konto ankommt** — eine regelmäßige Überweisung aufs Sparkonto, eine Umbuchung von deinem Girokonto, Zinsen, die die Bank gutschreibt. Beides wird über die ganzen Kalendermonate gemittelt, in denen Balance das Konto gesehen hat, höchstens sechs — ein Monat zählt, sobald er vorbei ist und das Konto an seinem Ersten schon da war —, sodass ein im Juli eröffnetes Konto, auf das jeden Monat 500 € gehen, 500 € zeigt. Vor dem ersten ganzen Monat gibt es kein Tempo. Eine Korrektur nach unten wird ignoriert, ebenso Geld, das abfließt: Das Tempo zählt, was hereinkam, nicht wo der Saldo am Ende steht.

:::

**Im Rückstand** erscheint nur, wenn drei Dinge gleichzeitig zutreffen: ein Zieldatum in einem späteren Monat, ein Saldo unter dem Ziel und ein Durchschnitt über mindestens einen ganzen Monat, der unter dem liegt, was das Datum braucht — auch bei einem Konto, auf dem in diesen Monaten nichts ankam. **Erreicht** erscheint, sobald der Saldo weniger als ein halbes Prozent vom Ziel entfernt ist; dort erreicht der gerundete Prozentsatz 100. **Im Plan** setzt voraus, dass das Tempo gemessen wurde und ausreicht.

Alles andere — jedes Ziel, bei dem sich das Tempo gar nicht messen ließ — zeigt einen **Strich**, und das ist der nützliche Fall. Ein Ziel ohne Zieldatum hat kein Tempo, das sich messen ließe. Ebenso eines, dessen Zielmonat dieser Monat ist oder schon hinter dir liegt, weil keine ganzen Monate mehr übrig sind, durch die man teilen könnte. Und ebenso ein Konto, das Balance noch keinen ganzen Kalendermonat lang gesehen hat. Keines davon gilt als **Im Plan**, denn ein Strich bedeutet *nicht gemessen* und nie *in Ordnung*.

Dieselbe Regel verzerrt auch in die andere Richtung. Ein einziger neu eingegebener Saldo wird über sechs Monate verteilt, egal wann das Geld tatsächlich ankam; wer also nach einem ruhigen Jahr einen Sparsaldo um 3.000 € nach oben korrigiert, sieht 500 € pro Monat, und zwar ab dem Folgemonat sechs Monate lang. Die Korrekturen, die gezählt werden, sind die, die du am Konto selbst vornimmst: den Saldo eines manuellen Kontos neu eingeben oder die Anpassung übernehmen, die der Saldoabgleich bei einem verknüpften Konto anbietet. Unter [Salden](../balances.md) steht, was es bedeutet, einen Saldo neu einzugeben.

**Die Warnung auf dem Dashboard liest dasselbe Tempo.** Sie warnt nur, wenn das Tempo gemessen wurde und hinter dem zurückbleibt, was das Zieldatum verlangt. Wo die Zeile einen Strich zeigt, gibt es auch keine Warnung, und ebenso wenig, wo gar nichts ankam: Die Zeile steht dann im Rückstand, aber es gibt kein Tempo, das die Warnung nennen könnte. Siehe [Benachrichtigungen](../notifications.md).

### Wenn es keine Ziele gibt {#when-there-are-no-goals}

Die Karte versteckt sich nicht. Sie sagt, was sie erscheinen lassen würde:

> Ein Ziel gibt deinen Ersparnissen ein Ziel, und dieser Karte einen Grund.

**Ziel setzen** öffnet den Kontenbereich auf dem Dashboard, und die Zeile ergänzt, was gerade auf deinen Konten liegt, wenn es etwas zu ergänzen gibt.

## Einnahmen haben kein eigenes Ziel {#income-has-no-target-of-its-own}

Budgets und Ziele werden auf Ausgaben gesetzt. Es gibt in Balance keine Stelle, an der du angibst, was du in einem Monat zu verdienen erwartest, und etwas daran messen lässt.

Der Dialog **Budgets festlegen** nimmt einen Monatsbetrag pro *Ausgaben*kategorie der obersten Ebene, und beide Hälften dieser Beschreibung schränken ein. Einnahmen ist selbst eine Kategorie der obersten Ebene und wird von der Liste gestrichen, weil es um Einnahmen geht; Gehalt und Sonstige Einnahmen hängen unter Einnahmen, und Unterkategorien werden gar nicht aufgeführt. Die Umschlagseite ist noch enger — sie zeigt eine Kategorie erst, wenn diese einen Monatsbetrag trägt, und nichts setzt einen auf eine Einnahmenkategorie.

**Eine Zeile auf dem Budgetbildschirm nennt tatsächlich beide Hälften**, unter den vier Anzeigen: was dieser Monat kostet und was du an Einnahmen erwarten kannst. Die Kosten sind der volle Monatsbedarf aller Ziele zusammengezählt, bevor ein Euro davon zugewiesen ist — die Zahl *Cost to Be Me*, und sie beantwortet *was für ein Monat ist das* statt *wie stehe ich da*, weshalb sie ein Satz ist und keine fünfte Anzeige. Die Einnahmen daneben sind ein Durchschnitt der drei Monate vor diesem, und der Satz sagt das offen: Es ist eine Schätzung, und nach einem Jobwechsel liegt sie eine Weile daneben und stimmt dann wieder. Wenn die Einnahmen die Kosten nicht decken, dreht sich der Satz um und nennt die Lücke. Die zweite Hälfte fällt ganz weg, wenn es nichts gibt, woraus sich ein Durchschnitt bilden ließe — drei Monate ohne Umsätze oder Geld, das in einer Währung hereinkam, für die Balance keinen Kurs hat; das macht einen Durchschnitt unbeantwortbar, nicht kleiner.

Was an die Stelle eines Ziels tritt, ist Messung statt eines Versprechens. **Bereit zum Zuweisen** fragt nicht, was du verdienen wolltest: Sein Einnahmenposten ist jeder Euro, der diesen Monat hereinkam, wie viel das am Ende auch war. Die Prognose zum Monatsende nimmt die vorausschauende Hälfte der Frage und schätzt den Rest des Monats aus den Kategorien, die dir in mindestens drei der letzten sechs Monate Geld eingebracht haben und über diese Monate netto positiv waren — jede Kategorie kann sich qualifizieren, denn geprüft wird das Geld und nicht, wo die Kategorie im Baum sitzt. Du kannst diese Schätzung durch eine eigene Liste unter **Prognose: Einnahmekategorien (optional)** ersetzen, in **Einstellungen → Gehaltszyklus** — siehe [Was kommt](../forecast-and-subscriptions.md).

Der [Assistent](../copilot.md) hält dieselbe Linie. Bittest du ihn um ein Budget für Gehalt, für Einnahmen oder für etwas darunter und bestätigst seinen Vorschlag, wird nichts geschrieben: Er sagt in einem Satz, warum. Eine Unterkategorie lehnt er genauso ab und verweist für ihr Budget auf die übergeordnete Kategorie. Weder der Dialog noch der Assistent setzt ein Budget auf eine Einnahmenkategorie.

Bis zum 29. August 2026 lieferte die App noch die Texte für einen Einstellungsabschnitt namens **Einnahmeziele** — eine erwartete monatliche Einnahme pro Kategorie —, ohne dass ein Bildschirm sie zeigte oder ein Feld dahinterstand. Diese Texte wurden gelöscht, sodass der Name keinen Bildschirm mehr vorgaukelt, der nie gebaut wurde.

Wenn deine Frage ist, wie viel ein Konto *enthalten* soll und nicht, wie viel hereinkommen soll, ist das ein Sparziel — dazu der Abschnitt Sparziele auf dieser Seite.

## Wann du gezählt hast und was du gefunden hast {#when-you-counted-and-what-you-found}

Balance zu sagen, was ein Konto wirklich enthält, ist keine Zahlung, also steht es nicht in deinen Umsätzen: Ein Saldo ist hier etwas, das du angibst, und ihn zu korrigieren ändert diese Angabe, statt Geld zu bewegen. Was es aber tut: Es wird festgehalten. Öffne ein Konto auf dem Dashboard, und unter *Grund für die Änderung* steht, wann jemand den Saldo zuletzt neu angegeben hat:

| 3. Sept. | gezählter Saldo neu dargestellt · 5.500 € → 6.000 € |
|---|---|

Beide Zahlen, damit du siehst, was er war und was er wurde. Die meisten Konten zeigen diesen Block nie — ein verknüpftes Konto wird nur durch einen Saldoabgleich neu angegeben, und ein von Hand geführtes nur, wenn jemand nachzählt.

## Auf dem Handy {#on-a-phone}

Alles auf dieser Seite lässt sich auf dem Handy lesen. Nichts davon lässt sich dort einstellen.

Das Dashboard trägt eine Karte **Budgets** mit deinen drei budgetierten Kategorien mit den höchsten Ausgaben — was du ausgegeben hast, die Obergrenze und ein Balken für jede —, mit denselben zwei Summen in der Ecke, die ein großer Bildschirm oben auf seiner Karte zeigt: was du in budgetierten Kategorien ausgegeben hast und was diese Obergrenzen ergeben. Beide zählen eine Obergrenze mit ihrem Vorzeichen: Ein Umschlag, aus dem du mehr zurückgefordert als zugewiesen hast, senkt die Summe, statt als nichts zu zählen, und wenn die Obergrenzen zusammen nicht über null kommen, bleibt die Ecke leer, so wie der große Bildschirm seine Antwort weglässt. Es gibt kein Kartenmenü, kein Hover-Fenster und keinen Aufklappbereich für die Unterkategorien einer Gruppe. Einen leeren Zustand gibt es auch nicht: Ist nichts budgetiert, wird die Karte gar nicht gezeichnet, also führt auf dem Handy kein Weg zum Dialog **Budgets festlegen** und zu der Schaltfläche, die ihn öffnet, und auch keiner zum Assistenten, denn der läuft dort nicht. Der Balken wechselt die Farbe bei 80 % der Obergrenze statt bei 90 %.

Die Umschlagseite behält auf dem Handy ihren Platz unter **Einstellungen → Umschläge**, statt einen eigenen Tab zu bekommen, und dort berichtet sie, statt zu arbeiten: drei Summen — budgetiert, ausgegeben, verfügbar — über einer Tabelle mit Kategorie, Budget und Ausgegeben. Anfangssaldo, Verfügbar und Ziel stehen nicht in den Zeilen, und Bereit zum Zuweisen, der Vorschlag und das Zielfeld sind nicht auf dem Bildschirm. Geld zwischen Umschlägen zu verschieben geht nur am großen Bildschirm.

Sparziele erscheinen als die obersten drei: ein Ring, der Name, der Saldo im Verhältnis zum Ziel und ein Wort — **Erreicht**, **Im Rückstand**, **Im Plan** — oder ein Strich, wo sich das Tempo nicht messen ließ. Dieselben vier Zustände wie auf dem großen Bildschirm, auf dieselbe Weise entschieden: Das erreichte Ziel gewinnt gegen alles, was das Tempo sagt.

**Einstellungen → Manuelle Konten** zeigt für jedes Konto den Saldo, sein Ziel und einen Fortschrittsbalken und lässt dich ein Konto löschen. Das Ziel wird dort nur angezeigt: Ein Ziel und sein Datum setzt oder änderst du auf einem größeren Bildschirm.

## Woher das Geld dafür kommt {#where-the-money-for-them-comes-from}

Umschläge teilen Einnahmen auf. [Frei verfügbar](../safe-to-spend.md) beantwortet eine andere Frage — was auf dem Konto übrig bleibt, wenn die Rechnungen, die schon anstehen, beiseitegelegt sind. Die beiden müssen nicht übereinstimmen, und wenn sie es nicht tun, liegt es meist daran, dass eine Rechnung fällig ist, für die kein Umschlag gefüllt wurde.
