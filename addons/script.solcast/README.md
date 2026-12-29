# Solcast · Solarprognose 1.6.0

Inoffizielles Programm-Add-on für private Solcast-Hobbykonten. Das deutschsprachige Dashboard ist für Kodi 20 und neuer ausgelegt. Die ZIP-Datei enthält das Add-on mit Python-Quelltext, Hintergrunddienst und Grafiken. Es gibt keine zusätzlichen Add-on-Abhängigkeiten.

## Erste Einrichtung

1. Installiere **Solcast · Solarprognose** unter **HelixX23 Repository → Programm-Add-ons** oder per ZIP-Datei. Öffne das Add-on. Die ältere Offline-Vorschau ist ein separater Eintrag.
2. Kopiere im [Solcast Toolkit](https://toolkit.solcast.com.au/) den API-Schlüssel aus dem Kontomenü. Übernimm den Schlüssel und gegebenenfalls manuell eingetragene Anlagen-IDs mit allen Bindestrichen, wie sie im Toolkit stehen.
3. Trage unter **Konto und Anlagen** nur den Schlüssel ein. Lass die beiden Felder unter **Manuelle Anlagen-IDs (optional)** leer. Du kannst eigene kurze Anzeigenamen vergeben.
4. Überprüfe vor dem Speichern die Kategorie **API-Limit**. Mit den Vorgaben erkennt Kodi nach dem Speichern die Anlagen und lädt die Prognose. Verwende auf dem Gerät die Zeitzone deiner Anlage.
5. Drücke im Dashboard **OK → Abrufe und Datenstand**. Dort siehst du die erkannten Dachflächen, den letzten Prognoseabruf und das verbleibende Budget.

### Tippfehler im API-Schlüssel korrigieren

Während du den Schlüssel eingibst, kannst du auf der Kodi-Tastatur im Skin Zuhause rechts unter **Abbrechen** die Taste **Passwort anzeigen** wählen. Mit den Pfeiltasten unten auf der Bildschirmtastatur bewegst du den Cursor. **Passwort ausblenden** verdeckt die Eingabe wieder.

Für einen bereits gespeicherten Schlüssel gibt es ab Version 1.5.0 einen eigenen Editor.

1. Öffne **Einstellungen → Konto und Anlagen → API-Schlüssel anzeigen und bearbeiten**. Bestätige mit **Anzeigen**, wenn niemand mitliest.
2. Wähle mit **Links** oder **Rechts** das fehlerhafte Zeichen. Mit **OK** öffnest du die Tastatur. Gib dort nur den Ersatz ein. Das Plus am Ende steht für das Anhängen weiterer Zeichen.
3. Mit **Runter** erreichst du **Einfügen**, **Löschen** und **Rückgängig**. Einfügen setzt den Text vor das markierte Zeichen.
4. Wähle **Übernehmen** und speichere die Einstellungen mit **OK**. Danach kannst du **Verbindung testen** wählen.

**Zurück**, **Abbrechen** oder 90 Sekunden ohne Eingabe verwerfen die Änderungen im Editor. Das normale Schlüsselfeld bleibt verdeckt. Die Korrektur selbst löst keinen Solcast-Abruf aus. Nach dem Speichern gelten wieder deine Einstellungen für automatische Abrufe.

### Automatische Anlagenerkennung

Kodi liest die Liste deiner Anlagen einmal pro API-Schlüssel über HTTPS ein. Das Add-on berücksichtigt bis zu zwei eigene PV-Anlagen und filtert gekennzeichnete Solcast-Beispielanlagen heraus. Es ordnet die Dachflächen anhand ihrer Ausrichtung zu. Bei Südost und Südwest steht Südost an erster Stelle. Fehlt die Ausrichtung, verwendet Kodi nach Möglichkeit den Anlagennamen. Eigene Anzeigenamen haben Vorrang.

Das Add-on speichert im lokalen Kodi-Profil die IDs, kurze Solcast-Namen, Ausrichtungen, Winkel und den Stand der letzten Suche. Es speichert weder die vollständige Listenantwort noch die Standortkoordinaten. Mit **OK → Anlagen neu einlesen** übernimmst du Änderungen aus dem Solcast Toolkit. Bei ausgeschalteter Automatik startest du die Suche selbst über diesen Menüpunkt, über **Verbindung testen** oder zusammen mit **Prognose jetzt abrufen**. Das Tageslimit 0 pausiert auch die Suche.

### Zuordnung prüfen und tauschen

Öffne **Einstellungen → Konto und Anlagen**. Speichere Änderungen am Schlüssel oder an den IDs zuerst mit **OK**. Wenn du von Version 1.2.0 kommst, wähle einmal **Verbindung testen**. So ergänzt Kodi die bislang fehlenden Namen und Winkel. Die bisherigen Prognosen bleiben bei unveränderter Zuordnung erhalten.

- **Anlagen anzeigen** zeigt die Reihenfolge im Dashboard. Vergleiche je Dachfläche Anzeigename, Solcast-Name, Ausrichtung, Azimut und die letzten vier Zeichen der ID mit dem Toolkit. Bei Solcast entspricht beispielsweise −135° Südost und +135° Südwest. Ohne Winkelangabe bleibt die Richtung ungeprüft. Ein eigener Anzeigename ändert nur die Beschriftung.
- **Verbindungsdiagnose** zeigt die letzten Ergebnisse aus dem lokalen Speicher. Beide Ansichten lassen sich ohne Netzwerkzugriff öffnen.
- **Verbindung testen** ruft nur die Anlagenliste ab. Dabei werden keine Prognosen oder Rückblicke angefordert. Das Ergebnis belegt den Zugriff auf die Liste. Der Zugriff auf Leistungsdaten kann eigenen Beschränkungen unterliegen. Bei manueller Auswahl gleicht Kodi die IDs mit der Liste ab und lässt die Eingabefelder unverändert.

Falls Südost die Werte von Südwest zeigt und umgekehrt, aktiviere **Anlage 1 und 2 tauschen**, speichere mit **OK** und überprüfe die ID-Endungen unter **Anlagen anzeigen**. Die Anzeigenamen und Farben bleiben an ihrem Platz. Die zugehörigen Prognosen, Rückblicke und Diagnoseeinträge wechseln gemeinsam die Seite. Unter jedem Anzeigenamen siehst du weiterhin die tatsächlichen Solcast-Angaben zur zugeordneten ID.

Der Schalter wirkt im Dashboard und auf der Startseite des Skins Zuhause. Er ist standardmäßig aus und gilt für zwei automatisch erkannte oder manuell gewählte Anlagen. Bei einer einzigen Anlage hat er keine Wirkung. Der Tausch verändert weder dein Solcast-Konto noch das Tagesbudget. Zum Rückgängigmachen schaltest du ihn wieder aus. Wenn der Azimut im Toolkit falsch eingetragen ist, korrigiere ihn dort und lies die Anlagen neu ein.

**Manuelle Auswahl** – Vorhandene manuelle IDs werden weiterverwendet. Lösche beide IDs und speichere die Einstellungen, wenn du zur Erkennung wechseln möchtest. Um nur eine bestimmte Anlage zu nutzen, trage ausschließlich ihre Resource ID im ersten Feld ein. Die IDs findest du im Toolkit in den jeweiligen Anlagendetails.

Das Schlüsselfeld ist maskiert. Kodi kann Einstellungen im lokalen Profil im Klartext speichern. Schütze deshalb auch deine Profilkopien und Backups. Veröffentliche keine Einstellungsdateien. Das Add-on übermittelt den Schlüssel nur im Autorisierungsheader an die Solcast-API über HTTPS.

## Fernbedienung

| Taste | Funktion |
| --- | --- |
| Links / rechts | Heute und sechs weitere Tage durchblättern |
| Hoch / runter | Zwischen Gesamtansicht und den zwei Dachflächen wechseln |
| OK oder Kontextmenü | Status, manuelle Prognose, Anlagensuche, Einstellungen oder heutige Ansicht öffnen |
| Zurück | Dashboard schließen |

## Auf der Startseite von Zuhause

Verwende den Skin **Zuhause** und Solcast jeweils ab Version **1.1.0**. Nach der Einrichtung erscheint die Prognose unter dem Wetter. Drücke im Seitenmenü **Rechts** oder beim Wetter **Runter** und dann **OK**, um alle sieben Tage zu sehen. Mit **Zurück** kommst du zur Startseite.

Tagsüber stehen links die erwarteten Erträge für heute und morgen. Fehlen die ersten Stunden, zeigt **Heute noch erwartet** den Rest des Tages, sofern dafür vollständige Daten vorliegen. Die Kurven in der Mitte zeigen die Leistung in kW. Bei zwei Dachflächen steht Weiß für die Summe, Gold und Türkis für die einzelnen Flächen. Rechts siehst du die geschätzte Leistung und die Erträge je Dachfläche. Bei einer Dachfläche zeigt die Leiste eine goldene Kurve und rechts zusätzlich die Spitze und den Restertrag.

**Ab Sonnenuntergang** wechselt die Startseite mit Solcast 1.6.0 zu **Morgen erwartet**. Die Kurven, die Leistungsspitze mit Uhrzeit und die Erträge je Dachfläche beziehen sich dann auf morgen. Bei einer Dachfläche siehst du den Ertrag vor und nach 12 Uhr. Unter dem Tageswert steht die Prognose für übermorgen. Um Mitternacht wird aus „Morgen“ automatisch „Heute“. Der angezeigte Kalendertag bleibt dabei derselbe. Die Sieben-Tage-Ansicht und die Werte für andere Skins behalten ihre bisherige Bedeutung.

Der Dienst liest die Ortszeit des Sonnenuntergangs aus dem Kodi-Wetterfenster. Fehlt eine brauchbare Uhrzeit, verwendet er nachmittags das Ende der letzten produktiven halben Stunde, wenn die restliche Prognose vollständig ist. Ohne verwertbare Kurve greift wie in Zuhause die Ersatzzeit 20 Uhr. Fehlende Prognosen zeigt die Leiste als Strich an.

Die Leiste verwendet die gespeicherten Daten und verbraucht keine zusätzlichen Solcast-Anfragen. Der Dienst prüft die Umschaltung minütlich und zeichnet die Grafik bei einem Wechsel, bei neuen Daten und sonst alle fünf Minuten neu. **Stand** gibt den letzten erfolgreichen Prognoseabruf an.

## Wie das Tagesbudget funktioniert

Das [Solcast-Hobbykonto](https://docs.solcast.com.au/docs/section/rooftop-sites-hobbyist) erlaubt bis zu zehn Anfragen je UTC-Tag für alle Geräte und Anwendungen zusammen. Der Zähler unten rechts erfasst die Prognose- und Rückblickabrufe dieses Kodi-Profils. Die separate Metadatenabfrage der [Anlagenliste](https://github.com/BJReplay/ha-solcast-solar/blob/main/FAQ.md) belastet nach den Erfahrungen anderer Integrationen das Prognosekontingent nicht. Bei Verwendung in mehreren Profilen oder Geräten die Teilbudgets so wählen, dass sie zusammen das Kontolimit einhalten. Beispiel bei zwei Dachflächen und zwei Geräten mit demselben Konto sind 6 und 4 Anfragen.

| Einstellung | Wirkung |
| --- | --- |
| Tageslimit | 0 pausiert alle Abrufe. 1 bis 10 begrenzt die Anfragen dieses Profils. |
| Automatik | Bei laufendem Kodi prüft der Dienst den lokalen Zeitplan. Bei ausgeschalteter Automatik erfolgen nur bestätigte manuelle Abrufe. |
| Schätzwerte für den bisherigen Tag | Bei ausreichendem Budget verwendet die Automatik bis zu eine Runde am Tag für rückblickende Solcast-Schätzungen. |

Eine Runde lädt für jede konfigurierte Dachfläche entweder die Prognose oder den Rückblick. Bei zwei Flächen kostet eine vollständige Runde zwei Anfragen. Ein ungerades Restbudget von einer Anfrage bleibt dabei ungenutzt. Auch manuelle Abrufe und Fehlversuche zählen. Kodi reserviert eine Anfrage vor dem Netzwerkzugriff. Ein Neustart gibt verbrauchte Anfragen nicht wieder frei. Um 00:00 UTC beginnt ein neuer Zähltag. In Deutschland ist das 01:00 Uhr im Winter und 02:00 Uhr im Sommer.

Mit zwei Dachflächen und zehn Anfragen sind bis zu fünf Runden möglich. An einem normalen Tag mit bestehendem Datenbestand sind um 06:00, 09:00, 12:00 und 15:00 Uhr Ortszeit Prognosen eingeplant und um 18:00 Uhr ein Rückblick. Ohne Rückblick werden alle fünf Runden für Prognosen verwendet. Bei der Ersteinrichtung kann Kodi sofort Prognose und Rückblick laden, also bis zu vier Anfragen verbrauchen. Versäumte Zeitfenster werden nicht alle nachgeholt. Das Blättern zwischen Ansichten benötigt keine weiteren Abrufe.

## Was die Werte bedeuten

Solcast liefert Schätzwerte je halber Stunde. Die angezeigte aktuelle Leistung ist der Mittelwert des laufenden Intervalls. Für die Energie multipliziert das Add-on die kW mit der jeweiligen Dauer in Stunden. Der Restertrag berücksichtigt den noch ausstehenden Anteil des aktuellen Intervalls. Die Spitzenzeit bezeichnet den Beginn der stärksten bekannten halben Stunde. Solcast liefert hier keine Messdaten des Wechselrichters. Solarthermie ist nicht enthalten.

Ein Strich zeigt fehlende Daten an. Summen setzen vollständige Werte aller beteiligten Anlagen voraus. Bei fehlendem Vormittag zeigt das Dashboard nach Möglichkeit den verbleibenden Ertrag. Frühere Prognosen bleiben im lokalen Speicher und können durch rückblickende Schätzungen ersetzt werden. Die Grafik im Kodi-Add-on-Browser zeigt Beispieldaten.

## Fehlerbehebung

Öffne **Verbindungsdiagnose** über die Einstellungen oder mit **OK** im Dashboard. Kodi speichert für die Anlagensuche und je Dachfläche für Prognose und Rückblick das letzte Ergebnis mit Uhrzeit und den letzten Erfolg. Im Fehlerfall siehst du einen Hinweis und, falls vorhanden, den HTTP-Status. Die Diagnose speichert keine Serverantworten und zeigt keinen API-Schlüssel. Wenn die erneute Suche scheitert, bleibt die letzte erfolgreiche Zuordnung mit ihrem bisherigen Stand sichtbar.

- **DNS oder Zeitüberschreitung** – Prüfe den Internetzugang des Kodi-Geräts und die DNS-Einstellungen im Netzwerk. Bei einem Fehler am TLS-Zertifikat prüfe zuerst Datum und Uhrzeit.
- **HTTP 401 oder 403** – Prüfe bei 401 den API-Schlüssel und bei 403 den Zugriff des Kontos auf die angeforderte Funktion. Speichere Änderungen mit OK und wiederhole den Verbindungstest. Wurde ein Prognoseabruf angehalten, starte ihn nach der Korrektur einmal manuell.
- **HTTP 404** – Prüfe die Anlagenliste und manuelle IDs.
- **HTTP 402 oder 429** – Bei einem Tarif- oder Anfragelimit pausiert Kodi bis zum nächsten UTC-Tag. Prüfe deinen Tarif und welche Geräte das Konto nutzen. Weitere Hinweise zu [Solcast-Fehlercodes](https://docs.solcast.com.au/docs/errors).
- **Keine Daten** – Prüfe Schlüssel, Gerätezeit, Internetzugang und Tagesbudget. Versuche **OK → Anlagen neu einlesen**. Prüfe bei manueller Auswahl die eingegebenen IDs. Mit ausgeschalteter Automatik wähle **OK → Prognose jetzt abrufen**.
- **Veraltete Werte** – Öffne den Datenstand im Menü. Bei einem Verbindungsfehler bleiben vorhandene Werte mit ihrem ursprünglichen Zeitstempel im Speicher.

## Für Kodi-Skins

Der Dienst setzt im Home-Fenster unter anderem `Solcast.NowKW`, `Solcast.TodayKWh`, `Solcast.RemainingKWh`, `Solcast.TomorrowKWh`, `Solcast.Updated`, `Solcast.Used` und `Solcast.Limit`. Beispiel für ein Skin-Label ist `$INFO[Window(Home).Property(Solcast.TodayKWh)]`. Die Zahlen werden ohne Einheit mit deutschem Dezimalkomma ausgegeben. Fehlende Werte bleiben leer.

Ab 1.1.0 liefert `$INFO[Window(Home).Property(Solcast.Panel)]` den lokalen Pfad zur fertigen PNG-Grafik (1680 × 256 Pixel). Binde ihn direkt als Textur ohne Hintergrundcache ein. Bei leerem Wert sollte der Skin einen Hinweis anzeigen. Mit `RunScript(script.solcast)` öffnest du das Dashboard.

Die Textgrafiken verwenden DM Sans und Inter. Die zugehörigen SIL Open Font Licenses liegen in resources.
