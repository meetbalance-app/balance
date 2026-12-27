<!-- help
group: system
order: 5
summary: Was jeder Fehler, den Balance zeigen kann, wirklich bedeutet, ob du ihn verursacht hast und was du als Nächstes tust. Nichts hiervon kostet Daten.
keywords: Fehler, Fehlermeldung, fehlgeschlagen, Meldung, Code, Abgleichfehler, Anbieter, Datenbank, Sitzung nicht gefunden, OAuth, Weiterleitung, erneut versuchen, Request-ID
-->

# Wenn Balance einen Fehler zeigt

Das meiste, was hier schiefgehen kann, ist ein Gespräch mit deiner Bank, das schiefgeht, und fast nichts davon kostet dich etwas. Balance löscht bei einem Fehler nichts: Ein fehlgeschlagener Abgleich lässt deine Historie genau so, wie sie war, und versucht es beim nächsten Lauf erneut.

Diese Seite behandelt die Fehler, die sich selbst benennen. Wenn du keinen Fehler vor dir hast, sondern eine Zahl, die du nicht erwartet hast, ist das eine andere Frage — siehe [Salden](../balances.md).

## Wie ein Fehler aussieht {#what-an-error-looks-like}

Ein Fehler ist ein Satz, geschrieben von dem Teil der App, der nicht fertig werden konnte. Wo ein Bildschirm einen zeigt, ist es der eigene Wortlaut des Servers, keine Übersetzung eines Statuscodes. Der Server schreibt Englisch; wo die App für einen Code einen eigenen Satz hat, liest du ihn auf Deutsch.

Zwei Dinge können dabeistehen:

- **Ein Code**, etwa `sync.provider_error`. Das ist der Name, den die App einer *Art* von Fehler gibt, und nach ihm sind die Abschnitte unten geordnet.
- **Eine Request-ID**, eine lange Folge aus Buchstaben und Ziffern, die mit `req` beginnt. Sie verbindet das, was du gesehen hast, mit einer Zeile in den Protokollen. In einer eigenen Zeile unter dem Satz, mit der Schaltfläche **Kopieren**, steht sie auf diesen Bildschirmen: **Bank verknüpfen**; wenn du die Verknüpfung einer Bank erneuerst, im Konten-Panel oder auf dem Telefon; **Teste den Schlüssel** unter **Einstellungen → Banking aktivieren**; wenn du ein Konto neu lädst.

Zeigt ein Bildschirm keine ID, findest du die fehlgeschlagene Anfrage über ihre Uhrzeit unter **Einstellungen → Aktivitätsprotokoll**, Art **Technisch**.

## Die Bankverbindung {#the-bank-connection}

### Die Bank hat abgelehnt oder war nicht erreichbar {#sync-provider-error}

Code `sync.provider_error`. Was auch immer der Anbieter deiner Bank gesagt hat, unverändert weitergereicht.

Das heißt: Die Anfrage hat Balance verlassen und kam mit einer Fehlermeldung zurück. Häufige und harmlose Ursachen: Die Bank hat gerade einen Aussetzer, die Zustimmung ist abgelaufen oder die Bank verweigert ein Konto, das sie nicht mehr als verknüpft ansieht.

**Was du tun kannst.** Versuche es in ein paar Minuten erneut. Bleibt der Fehler, öffne das Zeilenmenü des Kontos im Konten-Panel — eine abgelaufene Verknüpfung meldet sich als Anbieterfehler und nicht als etwas Freundlicheres. Siehe [Deine Banken](../banks-and-consent.md).

**Beim Trennen.** Weigert sich der Anbieter, eine Verbindung zu schließen — nach einem Wechsel der App-ID oder des Zertifikats antwortet er mit einer Ablehnung statt mit „weg“ —, behält Balance die Verbindung, statt unter einer Warnung den eigenen Eintrag zu entfernen: Die Zustimmung bei der Bank läuft noch, und genau dieser Eintrag ist das, was ein späterer Versuch braucht. Bring die Zugangsdaten in Ordnung und trenne die Verbindung dann noch einmal. Eine Verbindung, die der Anbieter nicht mehr kennt, wird wie bisher entfernt.

### Diese Verbindung gibt es nicht mehr {#sync-session-not-found}

Code `sync.session_not_found`. Balance hat nach einem Konto oder einer Banksitzung gefragt, die es nicht mehr finden kann.

Meist heißt das, die Verknüpfung wurde entfernt — von dir, bei der Bank oder weil sie abgelaufen war und aufgeräumt wurde. Das Konto und seine Umsätze sind unberührt; nur die Verbindung ist weg.

**Was du tun kannst.** Öffne das Zeilenmenü eines beliebigen Kontos dieser Bank und wähle **Verknüpfung erneuern**. Deine Historie bleibt, wo sie ist.

### Dieses Konto hat keine Bankverbindung, die sich entfernen ließe {#sync-disconnect-not-supported}

Code `sync.disconnect_not_supported`. Balance sollte ein Konto trennen, hinter dem keine Banksitzung steht — eines, das du von Hand angelegt hast, oder eines, dessen Verknüpfung längst weg ist und das nur noch als lokale Daten weiterlebt. Es gibt keine Verbindung zu entfernen, und das Konto selbst zu entfernen würde seine Historie mitnehmen, was Trennen niemals tun darf.

Nichts hat sich geändert: Das Konto und jeder Umsatz darauf sind noch da.

**Was du tun kannst.** Wenn du das Konto nicht mehr sehen willst, nutze **Verbergen** auf seiner Karte im Konten-Panel — beim Verbergen bleiben die Umsätze erhalten. Das Dashboard bietet für ein solches Konto kein **Trennen** an; dieser Code erscheint also nur, wenn die Anfrage die App auf einem anderen Weg erreicht hat.

### Die Verknüpfung wurde unterbrochen {#sync-invalid-oauth-state}

Code `sync.invalid_oauth_state`. Die Meldung des Servers lautet auf Englisch: *Invalid or expired OAuth state. Please restart the connection flow.* Im Dialog **Bank verknüpfen** liest du sie so:

> Die Rückmeldung deiner Bank passte nicht zur Verbindung, die Balance gestartet hat – es hat zu lange gedauert oder wurde zweimal geöffnet.

Wenn du eine Bank verknüpfst, schickt Balance dich zu deiner Bank und wieder zurück und prüft dabei, ob die Rückkehr zu genau der Reise gehört, auf die es dich geschickt hat. Diese Prüfung ist fehlgeschlagen. Das passiert, wenn der Hin- und Rückweg zu lange gedauert hat, wenn der Tab aus dem Verlauf wieder geöffnet wurde oder wenn die Verknüpfung zweimal in zwei Tabs gestartet wurde.

Dieselbe Prüfung würde auch eine gefälschte Rückkehr abweisen; deshalb ist sie streng statt nachsichtig.

**Was du tun kannst.** Starte erneut über **Bank verknüpfen** und bring es in einem Durchgang zu Ende, in einem einzigen Tab.

### Die Bank hat die Verknüpfung nicht abgeschlossen {#sync-bank-declined}

Code `sync.bank_declined`. Deine Bank hat dich ohne den Code zurückgeschickt, den Balance braucht — weil du auf der Seite der Bank abgebrochen hast oder weil die Bank die Anfrage abgelehnt hat. Nichts wurde verknüpft, und die Verknüpfung, die du begonnen hast, ist geschlossen.

Der zurückgekehrte Tab sagt das, und der Dialog **Bank verknüpfen**, der sie gestartet hat, hört auf zu warten und sagt dasselbe.

**Was du tun kannst.** Starte erneut über **Bank verknüpfen** und bring es in einem Durchgang zu Ende. Lehnt die Bank jedes Mal ab, bietet sie das Konto vielleicht nicht über PSD2 an, oder der Zustimmungsbildschirm ist abgelaufen — siehe [Deine Banken](../banks-and-consent.md).

### Die Bank hat etwas geschickt, das Balance nicht verwenden konnte {#sync-invalid-provider-payload}

Code `sync.invalid_provider_payload`. Der Anbieter hat geantwortet, aber nicht mit dem, was das Protokoll verlangt — zum Beispiel mit einer Sitzung ohne Sitzungs-ID.

Diesen Fehler musst du nicht beheben. Mit deinen Daten und deiner Einrichtung ist alles in Ordnung.

**Was du tun kannst.** Versuche die Verknüpfung noch einmal. Wiederholt es sich, lohnt sich eine Meldung mit der Request-ID — das ist der Code, der am häufigsten bedeutet, dass sich auf der anderen Seite etwas geändert hat.

### Die Weiterleitungsadresse ist veraltet {#sync-redirect-url-outdated}

Code `sync.redirect_url_outdated`. Dieser Fehler erscheint nur auf einer Produktivinstallation:

> Bankverbindung kann nicht gestartet werden: deine Enable Banking Weiterleitungs-URL verweist noch auf Port :8000, der seit dem Sicherheits-Update nicht mehr erreichbar ist.

**Was du tun kannst.** Ändere sie unter **Einstellungen → Banking aktivieren** auf die `:3000`-Adresse deines Dashboards und registriere dann genau diese URL in deiner Anwendung bei Enable Banking — beide Seiten müssen dasselbe sagen. Die [Konfigurationsreferenz](../../self-hosting/configuration.md) nennt den Schlüssel.

### Die Schlüsseldatei fehlt {#sync-cert-missing}

Code `sync.cert_missing`. Balance signiert jede Anfrage an Enable Banking mit dem privaten Schlüssel, den du hochgeladen hast, und die Datei, in der dieser Schlüssel liegt, ließ sich nicht lesen — sie wurde nie hochgeladen, jeder Upload wurde abgelehnt, sie wurde verschoben oder ihre Berechtigungen haben sich geändert. Ein abgelehnter Upload speichert nichts und sagt unter **Einstellungen → Banking aktivieren**, warum: Die Datei enthielt keinen privaten Schlüssel, der Schlüssel ließ sich nicht lesen, oder es ist kein RSA-Schlüssel. Nichts wurde an die Bank geschickt; die Meldung nennt den Pfad, an dem Balance nachgesehen hat.

**Was du tun kannst.** Lade den Schlüssel unter **Einstellungen → Banking aktivieren** hoch — die `.pem`-Datei, die zum Zertifikat in deinem Enable Banking Control Panel gehört. Wird der Upload abgelehnt, sagt sein Satz, welche Datei du stattdessen wählst. Zeigt der Abschnitt den Schlüssel schon als hochgeladen und erscheint der Fehler trotzdem, dann gibt es die Datei, aber der Dienst kann sie nicht lesen: Gib sie wieder in den Besitz des Dienstbenutzers (`chown balance:balance` auf den Pfad aus der Meldung).

### Enable Banking akzeptiert den Schlüssel nicht {#sync-key-rejected}

Code `sync.key_rejected`. Balance hat eine Anfrage mit dem Schlüssel signiert, den du hochgeladen hast, und Enable Banking hat die Signatur abgelehnt — die eigenen Worte von Enable Banking, meist *Wrong signature*, folgen auf den Satz. Das heißt: Schlüssel und App-ID gehören nicht zusammen; der Schlüssel ist nicht die private Hälfte des Zertifikats, das im Control Panel unter dieser App-ID registriert ist. Nichts hat eine Bank erreicht; die Anfrage ist nie an der Tür von Enable Banking vorbeigekommen.

**Was du tun kannst.** Lade unter **Einstellungen → Banking aktivieren** entweder die `.pem` hoch, die zu dem Zertifikat gehört, das du registriert hast, oder trag die App-ID der Anwendung ein, zu der dieses Zertifikat gehört — und drück auf **Teste den Schlüssel**: Das kostet genau eine Anfrage und beantwortet genau diese Frage. Nennt die Antwort stattdessen die Weiterleitungsadresse, ist [Balance einen Namen geben](../giving-balance-a-name.md) die richtige Seite dafür. Das Paar lässt sich auch auf der Kommandozeile prüfen: `openssl x509 -noout -modulus -in cert.pem` und `openssl rsa -noout -modulus -in key.pem` müssen dieselbe Zeile ausgeben.

### Enable Banking ist nicht eingerichtet {#sync-not-configured}

Code `sync.not_configured`. Es ist keine App-ID für Enable Banking gesetzt, also wurde nichts an Enable Banking gesendet. SimpleFIN ist nicht betroffen.

**Was du tun kannst.** Trag die App-ID unter **Einstellungen → Banking aktivieren** ein.

## Dieser Rechner {#this-machine}

### Balance kann seine eigenen Einstellungen nicht speichern {#config-env-not-writable}

Code `config.env_not_writable`. Du hast unter **Einstellungen** etwas geändert, und Balance konnte es nicht speichern, weil die Datei, in der es diese Einstellung aufbewahrt, das Schreiben verweigert hat.

Es geht um Berechtigungen auf deinem Rechner, nicht um das, was du eingegeben hast. Balance läuft absichtlich in einer Sandbox: Es darf in sein `data`-Verzeichnis und in seine eigene `.env`-Datei schreiben und sonst nirgends auf der Festplatte. Ist eines der beiden nicht beschreibbar, lassen sich die Einstellungen, die in der Datei stehen, nicht speichern — die in der Datenbank aber schon; deshalb kann ein Teil einer Änderung durchgehen und ein anderer nicht. Die Meldung nennt die Datei und wiederholt, was das Dateisystem gesagt hat.

**Was du tun kannst.** Sieh unter **Einstellungen → System** nach: Die Zeile zur Beschreibbarkeit sagt, in welche der beiden Stellen Balance schreiben kann. Steht dort, dass die Konfigurationsdatei schreibgeschützt ist, sind die üblichen Ursachen ein Besitzerwechsel (die Datei gehört nicht mehr dem Dienstbenutzer) oder eine Installation, die ohne ihre Berechtigungen verschoben wurde. Nichts wurde halb geschrieben: Balance legt unter `backend/.env-backups/` eine Kopie der vorherigen Datei ab, bevor es sie neu schreibt.

### Eine Kopie der Datenbank lässt sich nicht öffnen {#backup-copy-refused}

Code `backup.copy_refused`. Eine Wiederherstellung unter **Einstellungen → System** hat eine verschlüsselte Kopie bekommen, die der Schlüssel dieses Servers nicht öffnet — die Kopie eines anderen Rechners oder die externe Kopie —, oder einen Wiederherstellungsschlüssel, der nicht zu ihr passt. Nichts wurde geändert.

**Was du tun kannst.** Gib den Wiederherstellungsschlüssel der Kopie in das Feld unter der Warnung der Wiederherstellung ein (den alten, wenn du inzwischen einen neuen erstellt hast). [Backups](../backups.md) sagt, woher er kommt.

### In der Datenbank ist etwas schiefgegangen {#sync-database-error}

Code `sync.database_error`. Ein lang laufender Auftrag — neu kategorisieren, Umbuchungen erneut prüfen, ein Konto neu laden, wiederkehrende Zahlungen erkennen — ist auf einen Speicherfehler gestoßen und hat angehalten.

**Nichts Halbes bleibt zurück.** Die Arbeit läuft in der Datenbank als ein einziger Schritt, der ganz oder gar nicht gilt: Bei einem Fehler wird alles zurückgerollt, statt halb angewendet zu bleiben.

**Was du tun kannst.** Versuche es erneut. Wiederholt es sich, lohnt ein Blick auf zwei Dinge: den freien Speicherplatz auf der Festplatte und ob gleichzeitig ein Backup oder eine Wiederherstellung läuft. Die Einzelheiten stehen unter **Einstellungen → Aktivitätsprotokoll**, und die Request-ID unter der Meldung, oder die Uhrzeit des Fehlers, führt dich zur richtigen Zeile.

### Etwas ist schiefgegangen, das keinen besseren Namen hat {#sync-unexpected-error}

Code `sync.unexpected_error`. Der ehrliche Fall: Ein Vorgang ist auf eine Weise gescheitert, die der Code nicht vorhergesehen hat, und die Meldung sagt genau das, statt eine Ursache zu erfinden.

**Was du tun kannst.** Versuche es erneut — erstaunlich viele dieser Fehler gehen von selbst vorüber. Wiederholt es sich, ist die Protokollzeile zu dieser Request-ID das Einzige, was sagt, was es wirklich war, und eine Meldung lohnt sich.

## Das Aktivitätsprotokoll {#setting-logs}

**Einstellungen → Aktivitätsprotokoll** zeigt eine Zeile pro Ereignis, das neueste zuerst:

> Was passiert ist, Zeile für Zeile.

**Es hält fest, was du getan hast und was die App für dich getan hat.** Zehn Arten von Zeilen, und das ist die ganze Liste: **Zugriff** (eine Anmeldung oder eine Sicherheitsänderung – ein Passkey, eine Authentifizierungs-App, Wiederherstellungscodes, ein API-Schlüssel, überall abmelden – oder ein abgewiesener Versuch oder eine abgewiesene Bestätigung, mit Adresse und Browser, die die Demo weglässt, und dem Passkey oder Wiederherstellungscode, den sie verwendet hat), **Abgleich** (ein Bankabgleich, der gelaufen ist, mit der Zahl der Konten und neuen Umsätze, oder der fehlgeschlagen ist, und warum), **Import** (eine Kontoauszugsdatei, mit den Zeilen, die sie gebracht hat, und denen, die übersprungen wurden), **Regel** (eine Regel angelegt, geändert, ein- oder ausgeschaltet oder gelöscht, mit ihrem Muster und wie viele Umsätze sie verschoben hat), **Kategorie** (eine Kategorie angelegt, umbenannt, geändert, archiviert, wiederhergestellt oder gelöscht; das Hauptbuch neu sortiert; eine Korrektur, die nicht gemerkt wurde), **Beleg** (ein Beleg hochgeladen, verknüpft oder gelöscht), **Backup** (ein Backup heruntergeladen oder wiederhergestellt; der nächtliche [Snapshot](../backups.md) schreibt keine Zeile), **Aktualisierung** (eine Aktualisierung gestartet), **Einstellung** (eine Einstellung geändert, und welche) und, wo die öffentliche Startseite läuft, **Warteliste** (ihre Adressen geöffnet, durchsucht, exportiert oder gelöscht, oder die Startmail versendet, mit der Zahl der Zeilen). Eine Zeile wird dort geschrieben, wo das Ereignis passiert, von demselben Speichervorgang, der es wahr macht — eine Aktion, die zurückgerollt wurde, hinterlässt also keine Zeile, die behauptet, sie sei passiert.

**So liest du es.** Jede Zeile hat vier Spalten: die Art, die Zeit, was passiert ist, und die Fakten, die dieser Satz braucht — eine Anzahl, einen Dateinamen, ein Muster. Die Zeilen von heute zeigen nur die Uhrzeit; ältere zeigen auch den Tag. Nichts ist farbig außer dem, was fehlgeschlagen ist: Eine abgewiesene Anmeldung, ein fehlgeschlagener Abgleich, ein abgebrochener Import stehen in der Fehlerfarbe, ohne Kasten und ohne Symbol, sodass eine Seite gewöhnlicher Zeilen ruhig wirkt und ein einzelner Fehler nicht zu übersehen ist.

**Vier Filter, eine Zeile.** Das Suchfeld durchsucht das Ereignis und seine Fakten, und **Nur Fehler** ist das Kontrollkästchen daneben. Rechts grenzt **Alle Arten** auf eine der neun ein — oder auf das technische Protokoll, siehe unten —, und der Zeitraum steht zu Beginn auf dem laufenden Monat bis heute und öffnet einen Kalender: zwei Klicks für den ersten und den letzten Tag, zweimal derselbe Tag für einen einzelnen Tag und **Heute**, **7 Tage**, **30 Tage** und **Alle** als Schnellauswahl. Der Kalender reicht nicht weiter als die Tage, die das Protokoll tatsächlich abdeckt — von der ältesten Zeile bis zur neuesten —, und die Tage außerhalb sind ausgegraut. Fünfundzwanzig Zeilen ergeben eine Seite; die Zeile über den Einträgen sagt, welche Zeilen du gerade siehst und wie viele Treffer es im Ganzen gibt, und rechts daneben stehen die Seiten. Das Protokoll lädt nicht von selbst neu: **Aktualisieren** liest es erneut.

**Wie lange es aufbewahrt wird.** Dreißig Tage. Ältere Zeilen werden jede Nacht entfernt, und die Seitenzeile sagt das auch — alle bis auf die Zeile des neuesten erfolgreichen Bankabgleichs, aus der **Zuletzt** auf der Seite **Abgleich & Zuordnung** das Datum liest, damit dieses Datum einen ruhigen Monat übersteht. Die Zahl ist `ACTIVITY_LOG_RETENTION_DAYS` in `backend/.env`, wenn du ein längeres oder kürzeres Gedächtnis willst; die [Konfigurationsreferenz](../../self-hosting/configuration.md) nennt den Schlüssel.

**Was nie darin steht.** Kein Betrag, kein Zahlungspartner, kein Umsatz. Die Zeile einer Regel trägt ihr Muster und eine Anzahl; die Zeile eines Imports den Dateinamen und eine Anzahl; die Zeile eines Abgleichs den Fehlersatz der Bank, wenn es einen gab. Das Protokoll ist eine Tabelle wie jede andere — aufbewahrt, mit dem Rest exportiert, mit dem Rest wiederhergestellt —, und es ist in der Annahme geschrieben, dass jemand es liest, der dein Hauptbuch darüber nicht sehen soll.

**Das technische Protokoll ist eine eigene Art.** Eine Request-ID landet nicht bei den neun Arten — sie landet im eigenen Journal des Backend-Dienstes, und das ist der zehnte Eintrag unter **Alle Arten**: **Technisch**. Es gehört nie zu „Alle Arten“, weil der Dienst auf einer viel genutzten Installation Tausende Zeilen am Tag schreibt und eine Liste, die sie mitführte, die neun darin ertränken würde. Wählst du es ausdrücklich aus, liest es das Journal für den eingestellten Zeitraum, das Neueste zuerst, und die vier Filter schneiden es genauso zu: Die Suche durchsucht die Zeile, **Nur Fehler** behält die Fehler. Jede Zeile zeigt die Stufe als Ereignis — **Fehler**, **Warnung**, **Info** — und den Teil der App, der die Zeile geschrieben hat, dann die Zeile selbst. Nur die neuesten zweitausend Zeilen eines Zeitraums werden gelesen; grenze Zeitraum oder Suche ein, um weiter zurückzureichen.

**Es hält fest, was der Dienst getan hat, nicht was du getan hast.** Ein Klick, der funktioniert hat, hinterlässt nichts; ein Klick, der fehlgeschlagen ist, hinterlässt die Methode und den Pfad, den er aufgerufen hat. Was darin steht: jeder Start, mit der Version, der Umgebung, ob die Bankverbindung eingerichtet ist und auf welchen Wert die Schwelle für langsame Anfragen gesetzt ist; jeder Abgleich und was er abgerufen hat, gezählt als erledigte Konten, fehlgeschlagene Konten und geschriebene Umsätze; die geplanten Aufträge; und eine Zeile für jede Anfrage, die fehlgeschlagen oder langsam war. Eine Zeile erscheint bei 4xx oder 5xx oder wenn eine Anfrage drei Sekunden oder länger gedauert hat — Health- und Metrics-Abfragen bleiben in beiden Fällen außen vor. Diese drei Sekunden sind `SLOW_REQUEST_MS` in `backend/.env`; setzt du den Wert auf null, fallen die langsamen Zeilen weg, und die Fehler bleiben. Die [Konfigurationsreferenz](../../self-hosting/configuration.md) nennt den Schlüssel. Sicherheitsereignisse sind die Ausnahme: eine Sperre, zu viele Versuche, eine Abmeldung, eine abgewiesene Prüfung von Passwort und Code in den **Einstellungen**, ein falsches Passwort bei der Einrichtung, ein misslungenes Entsperren mit Passkey. Suche nach `security event`.

**Was eine Request-ID findet.** Eine Zeile mit der Methode, dem Pfad (ein Name oder eine Zahl darin steht als Platzhalter da, etwa `{name}`), dem Status, der Dauer, der Adresse des Clients, dem Benutzer oder API-Schlüssel, der gefragt hat, und der ID selbst hinter `request_id=`. War der Fehler unbehandelt, landet im selben Moment eine zweite Zeile darunter: die Methode, der Pfad und die letzte Zeile der Ausnahme. Diese zweite Zeile trägt keine eigene ID. Die ID findet die Nachbarschaft; die Zeile darunter ist meist die Antwort.

**Wie lange das technische Protokoll aufbewahrt wird.** Es liest das Systemjournal; wie weit es zurückreicht, hängt also von der journald-Einstellung dieses Rechners ab und nicht von einer Einstellung in Balance. Balance führt getrennt davon eine eigene Kopie unter `backend/data/logs/balance.jsonl`: fünf Megabyte pro Datei, drei ältere Dateien dahinter, und die älteste fällt weg, wenn neue kommen. Nichts in Balance löscht nach Zeitplan. Auf einem Host, dessen Journal die Ausgabe des Dienstes nie aufgefangen hat, liest das technische Protokoll stattdessen diese Kopie.

**Was nicht im technischen Protokoll steht.** Die eigenen Zeilen von Balance werden zweimal geschwärzt: einmal durch einen Filter, den das Backend vor sein eigenes Logging setzt, Tracebacks eingeschlossen, und noch einmal auf dem Weg auf den Bildschirm oder ins ZIP. Zeilen des Frontend-Dienstes, die nur im ZIP stehen, werden nur im zweiten Durchgang geschwärzt. Zusammen entfernen sie:

- E-Mail-Adressen, IBANs, Telefonnummern mit Ländervorwahl und Kartennummern, die die Prüfsumme bestehen
- Bearer-Tokens, in eine URL eingebettete Zugangsdaten und den Wert hinter jedem Schlüssel namens `password`, `secret`, `session`, `cookie`, `csrf`, `authorization` oder `api_token`
- den Wert jedes Feldes, dessen Name auf `name` endet — Zahlungspartner, Gläubiger, Inhaber
- den Wert jedes Feldes, dessen Name auf `amount` oder `balance` endet — `new_balance`, `transaction_amount` — und von `rolled_over`, Beträge neben dem Zeichen, dem Code oder dem Kürzel einer Währung (`€`, `EUR`, `kr`, `zł`, `₹`), vor oder hinter der Zahl, und jede Folge von acht oder mehr Ziffern

Jedes davon wird zu einer Markierung in Klammern, die nennt, was sie ersetzt hat — eine `IBAN`, eine `EMAIL`, ein `AMOUNT` —, damit du siehst, dass etwas entfernt wurde, statt raten zu müssen.

:::warn Ein Filter erkennt Formen, keine Bedeutung

Er maskiert einen Zahlungspartner in einem Feld namens `name`, und genauso gern maskiert er einen Dateinamen oder einen Hostnamen, weil sie dieselbe Form haben. Den Namen eines Geschäfts mitten in einem gewöhnlichen Satz maskiert er nicht, weil nichts in diesem Text sagt, was er ist. Lies ein Protokoll, bevor du es öffentlich teilst. Der Filter entfernt die Formen, die er kennt; den Rest kannst nur du sehen.

:::

**Diagnose-ZIP.** Die Schaltfläche neben **Aktualisieren** lädt ein Diagnosepaket herunter: die Protokollzeilen beider Dienste, genauso maskiert, dazu das, wonach jeder, der dir hilft, als Nächstes fragen würde — Version, Migrationsstand, ob jeder Dienst läuft und wie oft er neu gestartet ist, Festplatten- und Datenbankgröße, der Zustand des Bankabgleichs und die Zahl der gefundenen Fehler, die letzten zehn davon ausgeschrieben. Die Konfiguration kommt nur mit Namen und Schalter hinein: welcher Anbieter eingestellt ist, ob ein Schlüssel vorhanden ist, nie der Schlüssel selbst.

Zwei Arten von Dingen darin gehören dir: die Dateipfade auf diesem Rechner und die Adressen, auf die diese Installation zeigt — die Weiterleitungs-URL, unter der dein Dashboard antwortet, und die Adresse des Assistenten, wenn er auf einem deiner eigenen Rechner läuft. Keins davon ist geheim. Beides ist ein Grund, das ZIP zu öffnen, bevor du es aus der Hand gibst.

**Wenn es leer ist.** Eine frische Installation sagt das:

> Noch nichts passiert. Das Protokoll füllt sich, während du Balance nutzt.

Ein Filter, der auf einer Installation mit Vorgeschichte nichts findet, sagt etwas anderes:

> Nichts entspricht diesen Filtern.

Auf einer Demo-Instanz liegt das Thema verschwommen hinter **Im Demo nicht verfügbar**: Die Zugriffszeilen einer öffentlichen Demo sind die Adressen anderer Leute.

## Enable Banking einrichten {#setting-eb}

Jeder Fehler oben setzt voraus, dass eine Bankverbindung besteht. Unter **Einstellungen → Banking aktivieren**, dem Abschnitt für Enable Banking, wird sie eingerichtet. Solange er leer ist, sagt der Bildschirm, was stimmen muss:

> Stimme drei Dinge hier und bei Enable Banking ab, dann liest Balance deine Konten.

und zeigt sie als drei nummerierte Schritte; sobald alle drei da sind, werden daraus drei abgehakte Zeilen mit je einer Aktion, und der Satz verkürzt sich auf das, was die Verbindung ist:

> Der Link, über den Balance deine Konten ausliest.

| Schritt | Was es ist |
|---|---|
| **Die App-ID** | die Kennung der Anwendung, die du registriert hast; sie reist bei jedem Aufruf mit, den Balance macht |
| **Diese Adresse, auch auf deren Seite** | die Adresse, auf der dein Browser landet, sobald du dich bei deiner Bank fertig angemeldet hast |
| **Das Zertifikat, das zu dieser App-ID gehört** | der private Schlüssel, mit dem Balance diese Aufrufe signiert |

Trotz seines Namens wird das Zertifikat nie als TLS-Zertifikat vorgezeigt — es signiert nur. Die andere Seite prüft mit der passenden öffentlichen Hälfte, der, die du im Enable Banking Control Panel hochlädst; dieser Rechner hält die private.

**Das sind deine Zugangsdaten, nicht die von Balance.** Die Anwendung ist im Control Panel von Enable Banking auf deinen eigenen Namen registriert, und das Schlüsselpaar gehört dir. Nichts wird vorausgefüllt ausgeliefert; eine frische Kopie von Balance verknüpft also keine Banken, bis du das getan hast — und eine Installation, die das nie tut, ist eine funktionierende Installation und keine kaputte, wie [Deine Banken](../banks-and-consent.md) erklärt.

**Nur Kontoinformationen.** Die Registrierung dient dem Lesen von Konten. Wenn Balance nach der Liste der Banken fragt, fragt es ausdrücklich nach dem Kontoinformationsdienst, sodass eine Bank, die nur Zahlungsauslösung anbietet, in der Auswahl gar nicht erst erscheint. Was dieser reine Lesezugriff erlaubt und was nicht, steht in [Deine Banken](../banks-and-consent.md).

**Wenn sie nicht gesetzt sind.** Schritt 3 ist eine Ablagefläche für die `.pem` statt einer abgehakten Zeile, und das Feld von Schritt 1 ist leer, mit einer App-ID aus lauter Nullen als Platzhalter. Nichts anderes beschwert sich, bis du es versuchst: **Bank verknüpfen** kann die Bankliste nicht abrufen, meldet, dass es die Banken für dieses Land nicht laden konnte, und bietet einen Link zum [Enable Banking Einrichtungsleitfaden](../../self-hosting/enable-banking.md).

**Beide Seiten müssen dasselbe sagen.** Das Ende der Adresse ist fest und wird als Teil des Feldes angezeigt:

> Der feste Teil ist fest; nur der Anfang gehört dir.

Eine frische Installation speichert `http://localhost:3000/api/v1/sync/callback`, bis du etwas anderes speicherst — der Installer schreibt diese Adresse nur neu, wenn sie leer ist oder noch auf der ausgemusterten `:8000`-Adresse steht. Dieser gespeicherte Wert funktioniert nur, wenn du Balance auf dem Rechner öffnest, auf dem es läuft; solange er noch drinsteht, schlägt der Bildschirm deshalb die Adresse vor, über die du Balance tatsächlich erreicht hast, und **Speichern** ist bereit. Genau dieselbe Zeichenfolge muss in deiner Anwendung bei Enable Banking registriert sein; **Kopieren** legt sie in die Zwischenablage, damit sie nie zweimal getippt wird. Balance weigert sich, eine Adresse zu speichern, die nicht mit `http://` oder `https://` beginnt und auf `/api/v1/sync/callback` endet; so fällt ein Tippfehler im Pfad schon hier auf und nicht erst auf dem Rückweg von deiner Bank. Den Anfang musst du weiterhin selbst richtig setzen, und für ihn gibt es eine Regel, die der Bildschirm in einer einzigen Zeile sagt:

> Enable Banking braucht https auf einem Namen. Eine IP-Adresse kann das nicht.

Diese Zeile steht unter dem Feld, solange der Anfang `http://` oder eine IP-Adresse ist, und verschwindet, wenn er `https://` auf einem Namen ist. Was ein Name braucht — DNS, einen Reverse-Proxy, ein Zertifikat, das sich selbst erneuert —, steht unter [Balance einen Namen geben](../giving-balance-a-name.md). Auf einer Produktivinstallation wird eine übrig gebliebene `:8000`-Adresse schon früher abgefangen — siehe [Die Weiterleitungsadresse ist veraltet](#sync-redirect-url-outdated).

**Speichern.** Ein einziges **Speichern** deckt beide Textfelder ab; es schickt, was du davon geändert hast, und wirkt sofort, ohne dass etwas neu gestartet werden muss. Eine App-ID lässt sich nicht leer speichern. Das Zertifikat hat gar kein Speichern. Es wird hochgeladen, sobald du die Datei auswählst, und geprüft, bevor es behalten wird: eine PEM-Datei, höchstens 64 KB, mit einem privaten Schlüssel, der sich tatsächlich einlesen lässt. Eine Datei, die nur das öffentliche Zertifikat enthält, wird abgelehnt.

Keins von beiden liegt in der Datenbank. Die zwei Textfelder landen in `backend/.env`, der Schlüssel in `backend/data/certs/`, beide nur lesbar für das Benutzerkonto, unter dem Balance läuft — deshalb hat eine Datenbank, die auf einem neuen Rechner wiederhergestellt wird, keine Bankverbindung, bis auch diese beiden zurückkopiert sind. [Backups](../backups.md) beschreibt, was du neben dem Snapshot aufbewahren solltest.

## Fehler ohne Code {#errors-that-carry-no-code}

Die meisten Meldungen in Balance stehen nicht auf dieser Liste, und das ist keine Lücke. Eine Meldung wie *„Wähle ein Konto aus“* oder *„Min. Betrag ist größer als Max. Betrag“* ist für den Moment geschrieben, in dem sie erscheint, und braucht keine eigene Seite: Die Meldung sagt selbst, was falsch ist und wo.

Wenn dir eine Meldung nichts Brauchbares sagt, lohnt es sich, das als Fehler in der Meldung zu melden, statt sie selbst entschlüsseln zu müssen.

## Was bei einem Fehler nie passiert {#what-never-happens-on-an-error}

:::key Scheitern zerstört nichts

- Ein fehlgeschlagener Abgleich ändert nichts. Deine Umsätze, Kategorien und Korrekturen sind so, wie sie waren.
- Ein fehlgeschlagener Hintergrundauftrag rollt zurück, statt die Hälfte seiner Arbeit liegen zu lassen.
- Ein regulärer Abgleich löscht nie Umsätze, ob er gelingt oder scheitert.

Ein vollständiger Reset eines Kontos und das Löschen eines Kontos fragen vorher; das Löschen einer Kategorie archiviert sie mit **Rückgängig**; die Einstellungen fragen nur dann vorher, wenn ihr Umschlag Geld enthält. Keiner davon passiert aus Versehen, und keiner davon ist ein Fehler.

:::
