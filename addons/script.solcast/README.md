# Solcast · Solarprognose 1.1.0

Inoffizielles Programm-Add-on für private Solcast-Hobbykonten. Das deutschsprachige Dashboard ist für Kodi 20 und neuer ausgelegt. Die ZIP-Datei enthält das Add-on mit Python-Quelltext, Hintergrunddienst und Grafiken. Es gibt keine zusätzlichen Add-on-Abhängigkeiten.

## Erste Einrichtung

1. Installiere **Solcast · Solarprognose** unter **HelixX23 Repository → Programm-Add-ons** oder per ZIP-Datei. Öffne das Add-on. Die ältere Offline-Vorschau ist ein separater Eintrag.
2. Öffne das [Solcast Toolkit](https://toolkit.solcast.com.au/). Den API-Schlüssel findest du im Kontomenü, die jeweilige **Resource ID** in den Details jeder Dachfläche. Kopiere jeweils nur den Wert.
3. Trage in Kodi unter **Konto und Anlagen** den Schlüssel und die IDs ein. Ordne die erste ID der Voreinstellung **Südost**, die zweite **Südwest** zu oder wähle eigene kurze Namen. Für eine einzelne PV-Anlage lass die zweite ID leer.
4. Überprüfe vor dem Speichern die Kategorie **API-Limit**. Mit den Vorgaben beginnt Kodi nach dem Speichern automatisch mit dem Abruf. Stelle das Gerät auf die Zeitzone deiner Anlage.
5. Drücke im Dashboard **OK** und wähle **Abrufe und Datenstand**, um den letzten erfolgreichen Prognoseabruf und das verbleibende Budget zu sehen.

Das Schlüsselfeld ist maskiert. Kodi kann Einstellungen im lokalen Profil im Klartext speichern. Schütze deshalb auch deine Profilkopien und Backups. Veröffentliche keine Einstellungsdateien. Das Add-on übermittelt den Schlüssel nur im Autorisierungsheader an die Solcast-API über HTTPS.

## Fernbedienung

| Taste | Funktion |
| --- | --- |
| Links / rechts | Heute und sechs weitere Tage durchblättern |
| Hoch / runter | Zwischen Gesamtansicht und den zwei Dachflächen wechseln |
| OK oder Kontextmenü | Status, manuelle Prognose, Einstellungen oder heutige Ansicht öffnen |
| Zurück | Dashboard schließen |

## Auf der Startseite von Zuhause – Vorschau

Aktualisiere den Vorschau-Skin und Solcast jeweils auf mindestens **1.1.0**. Nach der Einrichtung erscheint die Prognose unter dem Wetter. Drücke im Seitenmenü **Rechts** oder beim Wetter **Runter** und dann **OK**, um alle sieben Tage zu sehen. Mit **Zurück** kommst du zur Startseite.

Links stehen die erwarteten Erträge für heute und morgen. Fehlen die ersten Stunden, zeigt **Heute noch erwartet** den Rest des Tages, sofern dafür vollständige Daten vorliegen. Die Kurven in der Mitte zeigen die Leistung in kW. Bei zwei Dachflächen steht Weiß für die Summe, Gold und Türkis für die einzelnen Flächen. Rechts siehst du die geschätzte Leistung und die Erträge je Dachfläche. Nach der letzten produktiven halben Stunde erscheint dort bei vollständigen Daten die Tagesspitze. Bei einer Dachfläche zeigt die Leiste eine goldene Kurve und rechts zusätzlich die Spitze und den Restertrag.

Die Leiste verwendet die gespeicherten Daten und verbraucht keine zusätzlichen Solcast-Anfragen. Bei neuen Daten und sonst alle fünf Minuten zeichnet der Dienst die Grafik neu. **Stand** gibt den letzten erfolgreichen Prognoseabruf an.

## Wie das Tagesbudget funktioniert

Das [Solcast-Hobbykonto](https://docs.solcast.com.au/docs/section/rooftop-sites-hobbyist) erlaubt bis zu zehn Anfragen je UTC-Tag für alle Geräte und Anwendungen zusammen. Der Zähler unten rechts erfasst nur die Versuche dieses Kodi-Profils. Bei Verwendung in mehreren Profilen oder Geräten die Teilbudgets so wählen, dass sie zusammen das Kontolimit einhalten. Beispiel bei zwei Dachflächen und zwei Geräten mit demselben Konto sind 6 und 4 Anfragen.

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

- **Keine Daten** – Prüfe Schlüssel, unterschiedliche Resource IDs, Gerätezeit, Internetzugang und Tagesbudget. Mit ausgeschalteter Automatik wähle **OK → Prognose jetzt abrufen**.
- **Zugriff verweigert** – Prüfe Schlüssel und Anlagen-IDs. Korrigiere die Einstellungen oder versuche nach der Korrektur einen manuellen Abruf.
- **Anfragelimit bei Solcast** – Kodi pausiert weitere Abrufe bis zum nächsten UTC-Tag. Prüfe, welche Geräte das Konto nutzen.
- **Veraltete Werte** – Öffne den Datenstand im Menü. Bei einem Verbindungsfehler bleiben vorhandene Werte mit ihrem ursprünglichen Zeitstempel im Speicher.

## Für Kodi-Skins

Der Dienst setzt im Home-Fenster unter anderem `Solcast.NowKW`, `Solcast.TodayKWh`, `Solcast.RemainingKWh`, `Solcast.TomorrowKWh`, `Solcast.Updated`, `Solcast.Used` und `Solcast.Limit`. Beispiel für ein Skin-Label ist `$INFO[Window(Home).Property(Solcast.TodayKWh)]`. Die Zahlen werden ohne Einheit mit deutschem Dezimalkomma ausgegeben. Fehlende Werte bleiben leer.

Ab 1.1.0 liefert `$INFO[Window(Home).Property(Solcast.Panel)]` den lokalen Pfad zur fertigen PNG-Grafik (1680 × 256 Pixel). Binde ihn direkt als Textur ohne Hintergrundcache ein. Bei leerem Wert sollte der Skin einen Hinweis anzeigen. Mit `RunScript(script.solcast)` öffnest du das Dashboard.

Die Textgrafiken verwenden DM Sans und Inter. Die zugehörigen SIL Open Font Licenses liegen in resources.
