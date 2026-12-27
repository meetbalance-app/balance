<!-- help
group: system
order: 40
summary: Ein Konto, ein Passwort und ein zweiter Faktor, Sitzungen, die auf zweierlei Weise ablaufen, und die zwei Wege zurück, wenn du etwas verlierst.
keywords: sicherheit, passwort, 2fa, zwei-faktor, zwei faktor, zwei-faktor-authentifizierung, totp, authenticator, authenticator-app, wiederherstellungscodes, sitzung, sitzungsdauer, abmelden, überall abmelden, geräte, app-sperre, passkey, webauthn, api-schlüssel, api key, gesperrt, ausgesperrt, externe dienste, reverse-proxy, vertrauenswürdiger proxy, x-forwarded, secure-cookie, rp id
-->

# Anmelden und sicher bleiben

Balance hat ein einziges Benutzerkonto – deins. Es gibt kein Teilen, keinen zweiten Benutzer und keine Einladungen. Damit fällt eine ganze Klasse von Dingen weg, die schiefgehen können, und übrig bleibt ein kleinerer Rest, den es sich zu verstehen lohnt.

## Passwort und zweiter Faktor {#password-and-second-factor}

Die Einrichtung fragt nach beidem zugleich:

> Schütze dein Dashboard mit einem Passwort und Zwei-Faktor-Authentifizierung.

Das Passwort muss mindestens **12 Zeichen** – Leerzeichen am Anfang und Ende nicht mitgezählt – und darf höchstens 256 Zeichen lang sein. Beim Einrichten und beim Ändern lehnt Balance außerdem ein häufiges oder geleaktes Passwort ab, ebenso deinen Benutzernamen oder das Wort *balance*, von Großbuchstaben, Ziffern und Satzzeichen abgesehen; die Meldung sagt, was zutrifft. Der zweite Faktor ist eine gewöhnliche Authenticator-App – scanne den Code, oder tippe den Schlüssel von Hand ein, wenn die Kamera nicht mitspielt.

Die Anmeldung hat dann zwei Schritte: erst das Passwort, dann der sechsstellige Code. Ist für das Konto ein Passkey registriert, bietet der zweite Schritt außerdem **Mit Passkey bestätigen** an: Das Gerät prüft dein Gesicht, deinen Fingerabdruck oder deine PIN anstelle des Codes – dieselben zwei Faktoren in einer einzigen Geste. **Mit Passkey anmelden** im ersten Schritt überspringt auch das Passwort.

:::key Die Wiederherstellungscodes sind das ganze Sicherheitsnetz

Am Ende der Einrichtung zeigt Balance einen Satz Wiederherstellungscodes, ein einziges Mal:

> Bewahre diese Codes an einem sicheren Ort auf. Jeder Code funktioniert einmal und du siehst sie jetzt zum letzten Mal.

Nimm das wörtlich. **Jeder Code funktioniert einmal**, und Balance kann sie dir nicht noch einmal zeigen – sie werden nicht in einer Form gespeichert, die es zurücklesen könnte. Ein verlorenes Telefon ohne Wiederherstellungscode heißt: Der Weg zurück führt über den Rechner selbst. Das geht, ist aber eine Aufgabe für den Betreiber und keine Anmeldung.

Bewahre sie an einem Ort auf, der nicht das Telefon mit dem Authenticator ist. **Codes kopieren** legt sie in die Zwischenablage, für einen Passwortmanager; **Codes herunterladen** schreibt sie in eine Datei. Verweigert der Browser das Kopieren, zeigt die Schaltfläche **Kopieren fehlgeschlagen**: Markiere die Codes und kopiere sie von Hand, oder lade sie herunter.

**Wiederherstellungscodes** im Kontomenü, neben Passwort ändern, sagt dir, wie viele aus dem Satz noch übrig sind – eine Anzahl, nie die Codes selbst –, und gibt dir mit **Neuer Codesatz** einen neuen Satz, wenn du ein paar verbraucht oder die Liste verloren hast. Ein neuer Satz verlangt dein Passwort und den Code aus deiner Authenticator-App; die alten Codes funktionieren nicht mehr, sobald die neuen existieren, und die neuen werden einmal angezeigt, mit denselben Schaltflächen zum Kopieren und Herunterladen.

:::

### Ein neues Telefon {#two-step-verification}

**Zwei-Faktor-Authentifizierung**, im selben Menü neben Wiederherstellungscodes, richtet eine neue Authenticator-App ein, ohne Skript auf dem Server. Das Panel fragt nach deinem Passwort und dem Code aus der aktuellen App – oder nach einem Wiederherstellungscode, wenn das alte Telefon weg ist – und zeigt dann einen neuen QR-Code und seinen Schlüssel, wie bei der Einrichtung. Die aktuelle App funktioniert weiter, bis der erste Code aus der neuen stimmt, sodass du zwischen Scannen und Bestätigen nie ausgesperrt bist; der neue Schlüssel gilt zehn Minuten, danach bittet dich das Panel, von vorne zu beginnen. Deine Wiederherstellungscodes und Passkeys bleiben, wie sie sind.

## Wenn die Anmeldung scheitert {#when-sign-in-refuses}

Die Meldungen sind absichtlich genau, und eine davon ist eher ein Hinweis als eine Beschwerde:

> Diese Kombination stimmt nicht überein. Prüfe zuerst den Benutzernamen – Großbuchstaben zählen im Passwort.

Wiederholte Fehlversuche sperren das Konto für eine Weile:

> Konto nach zu vielen Versuchen vorübergehend gesperrt.

Die Sperre ist vorübergehend und wird von selbst wieder aufgehoben. Das soll das Raten teuer machen, also ist Warten die einzig richtige Reaktion – es gibt nichts zurückzusetzen.

## Wie lange du angemeldet bleibst {#how-long-you-stay-signed-in}

Zwei Uhren laufen, und die Sitzung endet, je nachdem, welche zuerst abläuft:

- **Inaktivität** – standardmäßig eine Woche, in der du Balance nicht benutzt.
- **Absolut** – standardmäßig dreißig Tage ab der Anmeldung. Entsperrst du die App mit einem Passkey oder bestätigst du dich mit Passwort und Code, beginnen sie von vorn.

Beide lassen sich auf diesem Rechner einstellen; die absolute Grenze kann dreißig Tage nicht überschreiten, egal worauf sie gesetzt ist. Die Einträge dazu stehen in der [Konfigurationsreferenz](../../self-hosting/configuration.md).

Abmelden beendet die Sitzung sofort, und du kannst **alle** Sitzungen auf einmal beenden – genau das Richtige, wenn ein Gerät verloren gegangen ist. Beides findest du unter [Geräte und Sitzungen](#setting-sessions).

## Geräte und Sitzungen {#setting-sessions}

Wo du angemeldet bist, eine Zeile pro Gerät:

> Wo du angemeldet bist. Melde ein Gerät ab, das du nicht erkennst.

Ein Gerät heißt so, wie sein Browser sich selbst nennt – *Safari on iPhone*, *Chrome on Windows*; diese Namen erscheinen auch in der deutschen Oberfläche so. Darunter stehen das Netzwerk, aus dem es sich angemeldet hat, und wie oft es sich angemeldet hat; die Zeile, von der aus du gerade liest, steht oben, sagt *dieses Gerät* und zeigt, seit wann. Sie ist nur diese eine Anmeldung: Ein zweiter Mac mit Safari zu Hause hat eine eigene Zeile und ein eigenes *Abmelden*. Andere Anmeldungen vom selben Gerät teilen sich eine Zeile, und ein Browser, der nichts über sich sagt, bekommt eine Zeile, *Unbekannter Browser*, mit seiner Anzahl. Eine Zeitangabe pro Zeile: wann das Gerät zuletzt gesehen wurde. Nichts hier identifiziert eine Person, und die Adresse selbst wird nicht angezeigt.

**Abmelden am Ende einer Zeile meldet dieses Gerät ab** – jede Anmeldung in der Zeile. Das Gerät ist abgemeldet, sobald es das nächste Mal etwas anfordert; deine anderen Geräte bleiben angemeldet. Dieses Gerät selbst hat keine solche Schaltfläche: Um dich hier abzumelden, nimm *Abmelden* im Kontomenü.

**Überall abmelden** ist die Schaltfläche ganz oben, und sie ist die richtige, wenn ein Telefon verloren gegangen ist: Jedes Gerät, das bei diesem Konto angemeldet ist, wird abgemeldet – auch dieses, und das sagt der Dialog, bevor er es tut –, und du landest auf dem Anmeldebildschirm. Vorher fragt sie dein Passwort und einen Code aus der Authenticator-App ab. Dabei werden auch alle Passkeys gelöscht, denn ein Passkey meldet dich von selbst an, und auf dem verlorenen Telefon könnte einer liegen; die App-Sperre schaltet sich hier aus, und du fügst deinen danach unter [App-Sperre](#setting-app-lock) wieder hinzu. Danach das Passwort zu ändern ist die andere Hälfte davon, denn eine Sitzung ist kein Passwort; ein neues fragt dieselben beiden ab, entfernt die Passkeys ebenfalls und schaltet die App-Sperre hier aus. Beide schalten außerdem jeden [API-Schlüssel](#setting-api-keys) aus: Mit einem Schlüssel kommt ein Skript ohne Passwort und ohne Code herein. Bestätigt der Server das Abmelden nicht, meldet sie niemanden ab und sagt das.

Eine neue Authenticator-App oder ein hinzugefügter oder gelöschter Passkey lässt andere Geräte angemeldet. Der Bildschirm dafür bietet dann **Andere Geräte abmelden** an: Dieses Gerät bleibt angemeldet, und deine Passkeys und API-Schlüssel funktionieren weiter.

Das Kontomenü in der Kopfzeile hat eine Zeile, die hierher führt.

## App-Sperre auf dem Telefon {#setting-app-lock}

Eine eigene, lokale Sperre für das Gerät in deiner Hand:

> Sperre die App lokal mit einem Passkey.

Das ist kein zweites Passwort. Es ist ein Gesicht, ein Fingerabdruck oder eine PIN, vom Gerät oder von einem Sicherheitsschlüssel geprüft, bevor Balance irgendetwas anzeigt:

> Die Sitzungsdauer kann länger sein, während diese lokale Sperre dein Dashboard beim erneuten Öffnen der App privat hält.

Genau um diesen Tausch geht es. Ohne die Sperre heißt eine lange Sitzung: ein offenes Dashboard für jeden, der das Telefon in der Hand hält; mit ihr kannst du die lange Sitzung behalten und zeigst deine Finanzen trotzdem nicht jedem, der es aufhebt.

Dafür braucht es einen Browser mit Passkey-Unterstützung:

> Dieser Browser unterstützt WebAuthn-Passkeys nicht. Verwende einen modernen mobilen Browser oder Safari/Chrome mit Biometrie.

Die Sperre gilt pro Gerät, und sie ersetzt die Anmeldung nicht – sie sitzt vor einer bestehenden Sitzung. Der Passkey kann auf dem Gerät selbst liegen oder auf einem anderen – einem Sicherheitsschlüssel per USB oder NFC oder einem Telefon über einen QR-Code –, und die Sperre fragt nach dem, den du in diesem Browser hinzugefügt hast.

**Beim Einschalten fragt sie zuerst nach deinem Passwort und dem Code aus deiner Authenticator-App.** Ein Passkey öffnet die App von selbst, ganz ohne die beiden, deshalb ist das Hinzufügen eines Passkeys so geschützt wie ein neuer Satz Wiederherstellungscodes: Eine offene Sitzung allein reicht nicht. Jeder Code funktioniert einmal – wenn du gerade einen verwendet hast, warte auf den nächsten.

**Jeder Passkey des Kontos steht unter dem Schalter,** eine Zeile pro Passkey, sobald es einen gibt: ob der Authenticator ihn als Passkey auf mehreren Geräten gemeldet hat oder als einen, der an ein einziges Gerät gebunden ist, wann er hinzugefügt wurde und wann er die App zuletzt entsperrt hat. Keine Namen – ein Passkey trägt keinen, und Balance fragt auch nicht nach einem. Die Zeile des Passkeys, mit dem dieser Browser die App entsperrt, sagt *dieses Gerät*. Das schmale Kreuz am Ende einer Zeile löscht genau diesen einen Passkey und lässt die anderen stehen; löschst du den mit *dieses Gerät* markierten, schaltet sich die Sperre in diesem Browser aus, weil nichts hier sie mehr öffnen könnte. **Zurücksetzen und erneut versuchen** ist etwas anderes und bewusst gröber: Es löscht alle Passkeys auf einmal, auf jedem Gerät. Die Schaltfläche erscheint nur, nachdem das Einschalten der Sperre fehlgeschlagen ist; sie sagt, was verschwindet, und fragt nach deinem Passwort und dem Code aus deiner Authenticator-App, bevor etwas gelöscht wird. Danach fügst du einen Passkey neu hinzu, mit dem nächsten Code.

**Ein fehlgeschlagener Versuch löscht nichts.** Meldet der Browser, dass dieses Gerät schon einen Passkey des Kontos hat – etwa nachdem die Sperre aus- und wieder eingeschaltet wurde, oder weil ein synchronisierter Passkey von einem anderen Gerät kam –, sagt die App das in einem eigenen Satz, statt einen Fehler zu melden.

## API-Schlüssel {#setting-api-keys}

Für Skripte und Heimautomatisierung:

> Benannte API-Schlüssel für externen Zugriff verwalten (Skripte, Heimautomatisierung etc.).

Zwei Dinge daran solltest du lesen, bevor du einen anlegst.

**Ein Schlüssel wird genau einmal angezeigt.**

> Schlüssel speichern — nach dem Schließen nicht mehr sichtbar.

**Löschst du einen, funktioniert sofort nicht mehr, was ihn benutzt hat.**

> {name} funktioniert sofort nicht mehr. Ein neuer Schlüssel ist ein anderes Geheimnis, daher bleibt alles, was diesen noch nutzt, unterbrochen.

Ein Schlüssel ist ein Weg an Passwort und zweitem Faktor vorbei, denn ein Skript kann keinen sechsstelligen Code eintippen. Behandle ihn wie ein Passwort: für jedes Skript und jede Anwendung einen eigenen, damit das Widerrufen des einen die anderen nicht lahmlegt.

## Womit dieser Rechner sprechen kann {#setting-integrations}

Die Bank ist die Verbindung, die Balance braucht, aber nicht die einzige Adresse im Code, und **Einstellungen → Externe Dienste** ist die vollständige Liste:

> Welche externen APIs Balance aufruft und was dein Server verlässt.

Das ist ein Katalog dessen, was der Code erreichen kann, kein Protokoll dessen, was er erreicht hat. Jeder Eintrag steht darin, ob er hier eingeschaltet ist oder nicht – die inaktiven auszublenden würde eine andere Frage beantworten als die, die jemand tatsächlich stellt, der Balance selbst betreibt.

Die Einträge selbst – Name, Zweck, Anlass und was gesendet wird – liefert der Server, und sie stehen auch in der deutschen Oberfläche auf Englisch; deshalb zitiert diese Seite sie auf Englisch.

| Dienst | Wofür | Was diesen Rechner verlässt |
|---|---|---|
| **Enable Banking** | die Bankverbindung | deine Zustimmung bei der Bank; Konten und Umsätze kommen in die andere Richtung zurück |
| **Enable Banking (bank logos)** | das Logo einer verbundenen Bank neben ihren Konten | welche Bank du nutzt – dein Browser fragt |
| **SimpleFIN Bridge** | die Bankverbindung in den USA und Kanada | einmal das Setup-Token, danach bei jedem Abruf der Zugang, den es eingebracht hat – hier verschlüsselt gespeichert; Konten und Umsätze kommen in die andere Richtung zurück |
| **European Central Bank** | die täglichen Euro-Referenzkurse | nichts; es wird eine öffentliche Datei heruntergeladen |
| **CoinGecko** | Kryptokurse, für die Bewertung | Coin-Kennungen |
| **Blockstream** | der Saldo einer Bitcoin-Wallet | deine öffentliche BTC-Adresse |
| **Etherscan** | der Saldo einer Ethereum-Wallet | deine öffentliche ETH-Adresse |
| **CARTO (map tiles)** | die Karte rund um den Ort eines Umsatzes | der Kartenausschnitt, der gerade gezeichnet wird – dein Browser fragt |
| **Anthropic (category proposals)** | eine vorgeschlagene Kategorie für einen Zahlungspartner, bei dem Balance unsicher ist – nur wenn du es einschaltest | der Name eines Zahlungspartners und eine Zeile Beschreibung, ein Name aus Initialen und Nachname als Code (ein Vorname allein geht so, wie er geschrieben ist); Kontonummern, Datumsangaben, Beträge und lange Zahlen werden aus der Zeile entfernt |
| **AI provider (assistant)** | wie der Assistent deine Fragen versteht, sein Gespräch, seine Zusammenfassung und warum ein Befund unter Einblicke auffiel – nur mit einem Anbieter, den du wählst | deine Frage und das Gespräch, deine Kategorie- und Kontonamen, die hier berechneten Summen, eine kurze Zusammenfassung dieses Monats und bis zu 30 Fakten, die er sich über dich merkt; bei einem Befund unter Einblicke eine Reise ins Ausland als Land, Zahl der Tage und Zahl der Zahlungen, nie mit Datum; einzelne Umsätze nur, wenn du ihm das Lesen erlaubst |
| **GitHub (updates)** | ob eine neuere Version erschienen ist, und der Download, wenn du aktualisierst | die Version, die diese Installation ausführt |
| **jsDelivr (API reference)** | das Skript hinter der Seite mit der API-Referenz, wenn diese Installation keine eigene Kopie davon hat | nichts; dein Browser lädt eine öffentliche Datei herunter |
| **Mail server (SMTP)** | E-Mail-Benachrichtigungen und geplante Berichte, über den Server, den du einstellst | die Benachrichtigung oder der Bericht, an die Adressen, die du festlegst |
| **Notification channels** | Benachrichtigungen und die Zusammenfassung des Assistenten an Discord, Telegram, Slack, Pushover, Gotify, E-Mail oder jede andere Adresse, die du hinzufügst | Titel und Text der Benachrichtigung |
| **Web push** | Push-Benachrichtigungen an einen Browser oder ein Telefon, auf dem du sie eingeschaltet hast | die Benachrichtigung, versiegelt für dein Gerät |
| **Off-site backup** | eine Kopie des täglichen Datenbank-Snapshots auf einem anderen Rechner, vom Betreiber eingerichtet | die ganze Datenbank, verschlüsselt, bevor sie den Rechner verlässt |
| **Report renderer (hosted)** | druckt die PDFs einer gehosteten Installation; eine selbst gehostete ruft ihn nie auf | der fertige Bericht, bei einem geplanten Bericht seine Daten, samt der Namen, die er auslässt |

Öffnest du eine Zeile, zeigt sie den Host, der aufgerufen wird, was den Aufruf auslöst, was gesendet wird und ob ein Schlüssel im Spiel ist. Bei den Einträgen, um die sich Leute Sorgen machen, sagt Balance es so klar, dass es sich lohnt, es hier zu wiederholen. Zu den Wechselkursen:

> Nothing — downloads a public daily rates file.

Und zu einer Krypto-Wallet, der einzigen Stelle, an der eine dauerhafte Kennung von dir diesen Rechner verlässt:

> Your public BTC address(es). A balance read only.

Eine Adresse ist nicht dasselbe wie ein Coin-Name. Die Kurse werden mit einer festen Liste abgefragt – Bitcoin und Ethereum, dieselbe Anfrage von jeder Installation –, also sagt dieser Aufruf nur, dass irgendjemand einen Kurs wissen wollte. Eine Adresse gehört dir, sie bleibt deine, und alles, was diese Wallet je tut, hängt an ihr. Balance schickt nur dann eine, wenn du eine Wallet zum Beobachten hinzufügst.

Und zur Karte, einem von drei Einträgen, die dein Browser aufruft und nicht der Server – die Banklogos sind ein weiterer, und die Adresse eines Logos nennt deine Bank; das Skript der API-Referenz ist der dritte und nennt nichts:

> The map area around a transaction's place, at street level — so it says where you paid. Your browser asks, not the server.

Wo eine Stadt liegt, weiß Balance aus seiner eigenen Tabelle; nichts wird extern nachgeschlagen, um die Stecknadel dorthin zu setzen. Ein Ort, den die Tabelle noch nicht kennt, bekommt eine leere Karte mit einem Satz, der das sagt, und es werden keine Kacheln angefragt.

Und der eine Eintrag, der Text aus deinen Umsätzen an ein Modell schickt – aus, bis du ihn unter **Ablage** einschaltest, wo du die genauen Zeilen vorher siehst:

> A counterparty's name and one description line; a name written as initials and a surname is replaced by a code, a first name on its own goes as written. No amounts, account numbers or dates, also where the bank wrote one into the text; a bare number of up to four digits stays in the name, as it is usually a shop's number.

Er fragt pro Zahlungspartner einmal – sofort, wenn du ihn einschaltest, danach nachts für die, nach denen er noch nicht gefragt hat –, und seine Antwort ist immer nur ein Vorschlag auf dem Bildschirm *Fragen*: Er ordnet nie selbst einen Umsatz einer Kategorie zu.

Nichts in der Liste lädt deine Umsätze hoch, außer du richtest es so ein – die externe Kopie enthält die ganze Datenbank, verschlüsselt, und der Assistent schickt einzelne Umsätze nur, wenn du ihm erlaubst, sie zu lesen. Im Bank-Eintrag sagt die Zeile **Sendet**, in welche Richtung er sie bewegt:

> OAuth consent + account/transaction reads. No payment initiation.

Die Liste auf dem Handy zeigt stattdessen seinen Zweck: PSD2, nur lesend.

### Was die Statusanzeigen bedeuten {#what-the-badges-mean}

Jeder Eintrag trägt eine von vieren, und drei davon sagen etwas darüber, wie diese Installation eingerichtet ist.

**Aktiv** heißt, die Prüfung hinter dieser Funktion hat mit Ja geantwortet: Eine Enable-Banking-Anwendungs-ID ist eingerichtet, eine Bank ist verbunden (für ihr Logo), SimpleFIN ist verbunden, der Assistent hat einen Anbieter, ein Mailserver ist eingestellt, ein Benachrichtigungskanal ist eingeschaltet, ein Browser hat Push eingeschaltet, die letzte externe Kopie ist durchgelaufen, oder du hast mindestens eine Krypto-Wallet. Diese letzte Prüfung zählt Wallets, nicht Blockchains – eine einzige Bitcoin-Wallet macht CoinGecko, Blockstream *und* Etherscan aktiv. Die Update-Prüfung ist Aktiv, wo die Updates von GitHub kommen; Aus ist sie anderswo und dort, wo die eigenen Aktionen des Betreibers abgeschaltet sind, wie in einem gehosteten Container.

**Aus** ist dieselbe Prüfung mit der Antwort Nein: optional, nicht eingerichtet, es wird nichts gesendet.

**Funktioniert nicht** gibt es nur bei dem einen Eintrag, der sich merkt, wie sein letzter Lauf ausging, den Kategorievorschlägen: eingeschaltet, und der letzte Lauf ist fehlgeschlagen. Das sagt auch die rote Zeile unter dem Schalter in **Einstellungen → Ablage**, und nach dem nächsten Lauf, der klappt, zeigt der Eintrag wieder **Aktiv**.

**Verfügbar** heißt: ohne Schlüssel und Teil des gewöhnlichen Betriebs, es gibt also keine Einstellung, die sich zurücklesen ließe. Die Kurse der Zentralbank und die Kartenkacheln erscheinen immer so; jsDelivr nur dort, wo dieser Installation die eigene Kopie des Skripts der API-Referenz fehlt, und Aus, wo die Kopie vorhanden ist. Das ist keine Behauptung, dass eine Anfrage gestellt wurde – es heißt nur, dass nichts eingeschaltet werden muss, damit eine passiert. Die geplante Aktualisierung der Kurse zum Beispiel läuft nur, wenn du etwas in einer zweiten Währung hältst, außer `FX_AUTO_REFRESH` ist an, und das ist standardmäßig **aus**.

Die Zeile Authentifizierung in einem geöffneten Eintrag endet mit **Erforderlich** oder **Optional**. Nur die Bankverbindung ist Erforderlich. Etherscan ist der einzige Eintrag mit einem eigenen API-Schlüssel, und in der Zeile Authentifizierung steht, dass es auch ohne geht:

> Funktioniert ohne Schlüssel; ein Schlüssel erhöht das Ratenlimit

Dieser Schlüssel ist `ETHERSCAN_API_KEY`, zu finden in der [Konfigurationsreferenz](../../self-hosting/configuration.md).

### Was der Katalog nicht abdeckt {#what-the-catalogue-does-not-cover}

Die Liste wird von Hand gepflegt, und eine Prüfung sorgt dafür, dass sie zum Quellcode passt: Jede Webadresse im Code ist ein Host auf der Liste oder eine, die kein Aufruf ist – ein Link, ein Beispiel, ein Name innerhalb eines Dateiformats.

Wo du oder dein Browser die Adresse wählt, steht ein Eintrag für die ganze Art. **AI provider (assistant)** ist der Anbieter, auf den der Assistent gerade eingestellt ist – ein Cloud-Anbieter, ein Modell auf diesem Rechner oder keiner –, siehe [Der Assistent](../copilot.md). **Notification channels** gehen an den Zustelldienst, den du nennst, und es gibt keinen, bis du einen hinzufügst – siehe [Benachrichtigungen](../notifications.md). **Web push** läuft über den Push-Dienst des Browsers, in dem du es eingeschaltet hast, und kann unterwegs nicht mitgelesen werden:

> The alert, encrypted for your device: the push service sees that a message went to it and when, not what it says.

**Off-site backup** ist das Ziel, das der Betreiber nennt – siehe [Backups](../backups.md).

Zwei Dinge stehen nicht darauf. Links, die du selbst öffnest – der Quellcode, ein Ort auf Google Maps –, denen dein Browser nur folgt, wenn du klickst. Und die Pakete, die Installation und Aktualisierung aus ihren öffentlichen Registrys holen.

Ein Eintrag, der *doch* auf der Liste steht, wird nirgends eingestellt: **GitHub (updates)**. Solange du angemeldet bist, fragt Balance das GitHub-Repository, aus dem es aktualisiert, nach seiner neuesten veröffentlichten Version – beim Laden der Seite und danach einmal pro Stunde – und schickt dabei die Version mit, die es gerade ausführt. Bei einem anderen Host oder einem lokalen Spiegel fragt es nichts. Nichts über deine Finanzen geht mit, und kein Bildschirm hat einen Schalter dafür; die Betreibereinstellung, die die eigenen Aktionen des Servers abschaltet, schaltet auch das ab.

Das ist die ehrliche Grenze dieses Bildschirms. Er sagt dir, was dieser Build kontaktieren kann. Wenn du wissen willst, was dein Rechner tatsächlich kontaktiert hat, beobachte den Rechner.

## Auf dem Telefon {#on-a-phone}

Die Einstellungen sind auf dem Telefon ein Baum aus vier Gruppen – Bankverbindungen, Geld & Kategorien, Smart & Benachrichtigungen und System –, und eine Gruppe für Sicherheit ist nicht darunter. **App-Sperre** und **Geräte und Sitzungen** stehen in der dritten, neben der Zeile **Benachrichtigungskanäle** – die App-Sperre, weil das Telefon das Gerät ist, das sie sperrt; **API-Schlüssel** richtest du auf einem größeren Bildschirm ein. Passwort ändern, deine Wiederherstellungscodes und **Zwei-Faktor-Authentifizierung** stehen auf keiner der beiden Oberflächen in den Einstellungen: Diese drei sitzen im Kontomenü hinter der Initiale oben rechts.

Die Initiale oben rechts öffnet ein Fenster mit drei der Zeilen des Kontomenüs. **Wiederherstellungscodes** und **Zwei-Faktor-Authentifizierung** öffnen dieselben Panels wie auf einem größeren Bildschirm, über die ganze Breite, und tun dasselbe: die Anzahl der übrigen Codes und ein neuer Satz, und eine neue Authenticator-App, bestätigt mit dem aktuellen Code oder einem Wiederherstellungscode. **Geräte und Sitzungen** öffnet die Liste in den Einstellungen. Passwort ändern ist die einzige Zeile des Kontomenüs, die das Fenster nicht enthält; sie steht im Kontomenü auf einem größeren Bildschirm.

Die Geräteliste ist auf dem Telefon eine Karte pro Gerät – sein Name, das Netzwerk, wann es zuletzt gesehen wurde und die Zahl der Anmeldungen oder seit wann es angemeldet ist –, mit **Abmelden** unter jedem Gerät außer diesem. Die Schaltfläche fragt an Ort und Stelle nach, bevor sie etwas tut, und nennt das Gerät. **Überall abmelden** steht über der Liste und fragt genauso nach, mit denselben Worten wie der Dialog auf dem großen Bildschirm.

Die App-Sperre verdient einen zusätzlichen Satz, denn sie ist die Telefonfunktion auf dieser Seite. Die Sperre ist ein Schalter, der in einem Browser gespeichert ist, und der Passkey, der dort hinzugefügt wurde; schaltest du sie woanders ein, erreicht das also nicht das Telefon in deiner Hand – das ist die Pro-Gerät-Regel von oben, vom anderen Ende her gelesen. Unter dem Schalter listet das Telefon die Passkeys des Kontos wie ein größerer Bildschirm – auf mehreren Geräten oder auf einem, wann er hinzugefügt wurde und wann er die App zuletzt entsperrt hat, *dieses Gerät* bei dem, mit dem dieser Browser die App entsperrt –, und **Löschen** unter jedem entfernt genau diesen nach einer Rückfrage; löschst du den mit *dieses Gerät* markierten, schaltet sich die Sperre hier aus. **Zurücksetzen und erneut versuchen** gibt es nur auf einem größeren Bildschirm.

Die Anmeldung ist unverändert: Passwort, dann der sechsstellige Code. Abmelden kannst du an zwei Stellen, und nur eine davon fragt nach – die Initiale oben rechts öffnet ein Fenster, das zuerst fragt, während die Schaltfläche ganz unten in den Einstellungen dich beim Antippen sofort abmeldet.

**Einstellungen → Externe Dienste** gibt es auf dem Telefon, als Liste mit den Namen, wofür jeder da ist und welche Hosts er aufruft, mit einem farbigen Punkt anstelle der Anzeige **Aktiv** / **Aus** / **Verfügbar** / **Funktioniert nicht**. Der Rest dessen, was ein Eintrag enthält – was den Aufruf auslöst, was diesen Rechner verlässt, ob ein Schlüssel im Spiel ist und **Erforderlich** oder **Optional** –, steht auf einem größeren Bildschirm.

## Wo Balance tatsächlich sitzt {#where-balance-actually-sits}

Das Frontend ist in deinem Netzwerk erreichbar; das Backend lauscht nur auf dem Rechner selbst und wird über das Frontend erreicht. Nichts an Balance ist öffentlich, außer du hast es bewusst freigegeben. Der einzige Aufruf, den es für sich selbst macht, ist die Update-Prüfung bei GitHub, die die laufende Version mitschickt und nichts von dir – sie steht in der Liste oben.

Die einzige ausgehende Verbindung, die Balance braucht, geht zum Anbieter deiner Bank, und die liest immer nur – siehe [Deine Banken](../banks-and-consent.md).

Den Zugang zu verlieren ist ein anderes Risiko, als Daten zu verlieren. [Backups](../backups.md) ist die andere Hälfte – und eine Sache von dort gehört auch hierher: Deine `.env` enthält den Schlüssel, der die verschlüsselten Werte in der Datenbank liest, auch dein Zwei-Faktor-Geheimnis. Wird eine Datenbank auf einem Rechner ohne diese Datei wiederhergestellt, bleiben diese Werte unlesbar, also gehören die Datei und das Backup an denselben Ort.

## Hinter einem Reverse-Proxy {#setting-trusted-proxies}

Wenn du Balance über einen Reverse-Proxy erreichst – Caddy, nginx oder Traefik, die TLS vor Port 3000 terminieren, auf diesem Rechner oder einem anderen –, musst du eine Einstellung setzen, und zwar eine Liste von Adressen: `TRUSTED_PROXY_IPS`, in der `.env`-Datei des Backends. Die Liste nennt die Maschinen, die *für den Besucher sprechen* dürfen. Eine Anfrage, die über einen Proxy kommt, trägt Header, die sagen, woher der Besucher wirklich kam und welche Adresse er eingetippt hat, und Balance glaubt diesen Headern nur, wenn die Gegenstelle auf dieser Liste steht.

:::figure behind-a-reverse-proxy

**Wer sie braucht:** jeder, dessen Browser Balance über einen Proxy erreicht. Füge die Adresse des Proxys der Liste hinzu – die Loopback-Einträge, die schon darin stehen, bleiben, denn das Frontend auf Port 3000 ist selbst der Proxy, hinter dem das Backend sitzt, und steht standardmäßig auf der Liste. Ein Proxy auf demselben Rechner ist ebenfalls Loopback und bereits abgedeckt.

**Wer nicht:** jeder, der Balance direkt unter der Adresse des Rechners öffnet, per IP oder per Hostname. Es gibt nichts hinzuzufügen und nichts zu ändern.

:::warn Was ohne sie schiefgeht
Hinter einem Proxy, der nicht auf der Liste steht, hält Balance den Proxy für einen gewöhnlichen Besucher und ersetzt, was er sagt. Daraus folgen zwei Dinge. Das Sitzungscookie wird ohne sein `Secure`-Flag gesetzt, weil beim Frontend reines HTTP ankam und es keinen Grund hat zu glauben, dass TLS einen Schritt vorher stattgefunden hat. Und ein Passkey kann an die falsche Adresse gebunden werden: Das Frontend reicht die Adresse weiter, die es bekommen hat; schreibt dein Proxy sie auf eine interne um, bindet sich der Passkey an genau diese Adresse – und der Browser lehnt ihn bei der Anmeldung ab, mit einer Meldung, die `WEBAUTHN_RP_ID` nennt. Diesen Wert direkt zu setzen funktioniert auch, und die [Konfigurationsreferenz](../../self-hosting/configuration.md) führt beide auf.
:::

**Beide Hälften lesen eine Zeile, und das Dashboard bearbeitet sie.** Einstellungen → Reverse-Proxy zeigt die Liste: die beiden Loopback-Einträge, die zum mitgelieferten Frontend-Proxy gehören und bleiben, egal was du speicherst, und deine Ergänzungen – je eine Adresse oder ein Bereich. Was du speicherst, erreicht Backend und Frontend-Proxy ohne Neustart, und der Bildschirm sagt das anhand der eigenen Antwort des Proxys: Der Proxy teilt dem Backend bei jeder Anfrage mit, welche Liste er anwendet, also ist *Dieselbe Liste* auf diesem Bildschirm gemessen und nicht angenommen. Zwei Dinge lehnt der Server ab, mit seiner Begründung auf dem Bildschirm: einen Bereich, der jede Adresse umfasst, und einen Bereich, der die Adresse enthält, von der aus du speicherst – ein Proxy, dem Balance glaubt, wer der Besucher ist, ist das Letzte, wozu ein Besucher sich selbst machen können sollte. Auf einer Instanz, deren Liste dein Betreiber vorgibt, zeigt der Bildschirm sie an und sagt, wer sie festlegt.

Die Datei von Hand zu bearbeiten funktioniert weiterhin: `TRUSTED_PROXY_IPS` in `backend/.env`, dann beide Dienste neu starten (`balance.service` und `balance-frontend.service`). Das Frontend meldet es außerdem in seinem eigenen Journal, einmal pro Adresse, wenn es einen Header von einer Gegenstelle ersetzt, der es nicht vertraut – diese Zeile nennt die Einstellung, und die Adresse, die sie nennt, ist die, die du hinzufügen musst. Die vollständige Einrichtung, mit der Konfiguration des Proxys selbst, steht in `docs/self-hosting/expose.md`; wenn ein falscher Wert dich ausgesperrt hat, zeigt `docs/self-hosting/locked-out.md` den Weg zurück.
