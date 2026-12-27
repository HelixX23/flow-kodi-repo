# HelixX23 Kodi-Repository

Kodi-Addons mit automatischen Updates. Läuft ab Kodi 19 (Matrix).

| Addon | Zweck |
| --- | --- |
| **Frigate Events Overlay** | Blendet Überwachungskameras ein, sobald [Frigate](https://frigate.video) etwas erkennt |

## In Kodi installieren

1. Die Datei [`repository.helixx23-1.0.1.zip`](https://github.com/HelixX23/flow-kodi-repo/raw/main/repository.helixx23-1.0.1.zip) herunterladen und auf das Kodi-Gerät kopieren.
2. In Kodi unter **Einstellungen → System → Addons** die Option **Unbekannte Quellen** einschalten.
3. **Addons → Aus ZIP-Datei installieren** wählen und die ZIP öffnen.
4. **Addons → Aus Repository installieren → HelixX23 Repository → Programm-Addons → Frigate Events Overlay** installieren.
5. In den Einstellungen des Addons die Frigate-Adresse eintragen und **Verbindung testen** wählen.

Ab dann holt Kodi neue Versionen von selbst.

**Wichtig:** Installiere das Addon aus dem Repository, nicht direkt aus seiner eigenen ZIP. Kodi aktualisiert ein Addon nur aus der Quelle, aus der es stammt, und eine ZIP hat keine. Ist das Addon schon aus der ZIP installiert, öffne es über das Repository und wähle **Installieren**, dann **Ja** und bei der Frage nach den Einstellungen **Nein**. Fehlt es danach in der Liste der installierten Addons, wähle im Repository noch einmal **Installieren**. Die Einstellungen bleiben erhalten.

**Ohne Dateikopieren:** Ist unter *Settings → Pages* die Veröffentlichung aus `main` / `(root)` eingeschaltet, kannst du in Kodis Dateimanager `https://helixx23.github.io/flow-kodi-repo/` als Quelle hinzufügen und die ZIP von dort installieren.

## Frigate Events Overlay

Benötigt Frigate 0.14 oder neuer.

| Adresse | Anmeldung |
| --- | --- |
| `192.168.1.10:5000` | keine, nur im eigenen Netz verwenden |
| `https://192.168.1.10:8971` | Benutzername und Passwort. Bei Frigates eigenem Zertifikat **TLS-Zertifikat prüfen** ausschalten |

Kodi speichert das Passwort unverschlüsselt. Lege dafür am besten einen eigenen Frigate-Benutzer mit der Rolle `viewer` an.

Kodi kann nur ein Video gleichzeitig abspielen. Die Kachel zeigt deshalb Einzelbilder (1 bis 5 pro Sekunde) ohne Ton.

### Bedienung

Solange eine Kachel sichtbar ist, reagiert sie auf das, womit du gerade bedienst. Einzurichten ist dafür nichts, und das Gerät spielt keine Rolle.

| Womit | Livebild öffnen | Kachel schließen |
| --- | --- | --- |
| Fernbedienung im Film (auch Fire TV und HDMI-CEC) | OK | Zurück |
| Fernbedienung im Menü | Menütaste ≡ | verschwindet von selbst |
| Tastatur im Film | Enter | Rücktaste oder Esc |
| Tastatur im Menü | C oder Menütaste | verschwindet von selbst |
| Maus | Kachel anklicken | Kreuz in der Ecke anklicken |

- Die Tasten gelten erst eine Sekunde nach dem Erscheinen der Kachel und danach sofort wieder normal.
- Im Film öffnet die Menütaste ≡ weiterhin die Steuerleiste von Kodi.
- Aus dem Livebild führen **Zurück** und **Stopp** zum Film zurück, an dieselbe Stelle.
- Meldet sich während eines Livebilds eine andere Kamera, schaltet OK auf sie um.
- Handy-Apps wie Kore senden Befehle statt Tasten, für sie gilt die Umbelegung nicht.
- Abschalten lässt sich das unter **Livebild → Kachel bedienbar**.

Unter **Livebild → Taste festlegen …** kannst du zusätzlich eine eigene Taste anlernen. Sie gilt immer und öffnet ohne Einblendung die Kameraübersicht. Vor dem Deinstallieren des Addons bitte **Taste entfernen** wählen, sonst bleibt sie belegt.

### Kamera-Knopf und Kameraübersicht

In der Playerleiste sitzt neben Wiedergabe und Stopp ein Kamera-Knopf. Im Film drückst du **OK, Runter, OK**, mit der Maus klickst du ihn an. **Zurück** führt aus jeder Ansicht wieder in den Film, an dieselbe Stelle. In der Standard-Oberfläche ist dafür nichts einzurichten.

Unter **Einstellungen → Kamera-Knopf** legst du fest:

| Einstellung | Bedeutung |
| --- | --- |
| Knopf öffnet | Übersicht aller Kameras, Livebild einer bestimmten Kamera, Birdseye oder die Liste der letzten Ereignisse |
| Knopf platzieren … | verschiebt den Knopf mit den Pfeiltasten oder per Mausklick auf der echten Playerleiste, OK speichert |
| Größe | 50 bis 200 % |
| Erreichbar mit | Pfeil nach unten, Pfeil nach oben oder nur mit der Maus |
| Knopf zurücksetzen | Platz, Größe und Pfeiltaste wie am Anfang |

Die **Kameraübersicht** zeigt alle Kameras mit laufend aktualisierten Bildern, bis zu 12 je Seite. OK öffnet das Livebild. Gibt es keines, erscheint die Kamera als großes Bild, Links und Rechts blättern dann weiter. Du findest die Übersicht auch im Menü des Addons und im Menü des Livebilds.

- Andere Oberflächen: In Estuary MOD V2 und Embuary sitzt der Knopf ebenfalls fertig in der Leiste. Bei allen übrigen steht er zunächst darüber, dann bitte einmal platzieren. Kodi merkt sich den Platz je Oberfläche.
- Belegt eine Oberfläche die Taste Runter in der Leiste selbst, wähle **Pfeil nach oben**.
- **Birdseye** ist die Gesamtansicht von Frigate. Dafür muss dort unter `birdseye` die Zeile `restream: true` stehen. Ab Werk zeigt Birdseye nur Kameras, auf denen gerade etwas passiert, mit `mode: continuous` immer alle.
- Fehlt für die gewählte Kamera oder Birdseye das Livebild, sagt das Addon Bescheid und öffnet die Übersicht.

### Livebild

Voraussetzung ist ein Livestream in Frigate: Die Kamera muss unter `go2rtc` eingetragen und Port `8554` vom Kodi-Gerät aus erreichbar sein. Fehlt der Stream, zeigt das Addon stattdessen ein großes Bild und hält den Film nur an. Dieses Verhalten lässt sich unter **Art** auch fest einstellen, zum Beispiel, wenn ein Streaming-Addon seine Videos nicht an derselben Stelle fortsetzen kann.

### Drehbare Kameras

Im Livebild einer drehbaren Kamera steuern die Tasten die Kamera. Bei fest montierten Kameras öffnet OK nur ein kleines Menü mit den Aufnahmen dieser Kamera.

| Was | Fernbedienung | Tastatur und Maus |
| --- | --- | --- |
| Schwenken | Pfeile: tippen für einen kleinen Schritt, halten zum Weiterdrehen | Pfeiltasten |
| Zoomen | Vorspulen und Zurückspulen oder Kanaltasten | F und R, Bild auf und ab oder Mausrad |
| Menü mit gespeicherten Positionen, Schrittweite und Aufnahmen | OK | Enter oder Mausklick |
| Steuerleiste von Kodi | Menütaste ≡ | M |
| Zurück zum Film | Zurück | Rücktaste, mit der Maus über **Livebild beenden** im Menü |

- Hat die Fernbedienung keine Spultasten: OK drücken und **Mit Hoch/Runter zoomen** wählen.
- Bewegt ein Tipp die Kamera zu weit oder zu wenig, stell die Schrittweite ein, getrennt für Schwenken und Zoomen. Am einfachsten geht das direkt im Livebild: OK drücken, **Schritt beim Schwenken** wählen und gleich ausprobieren. Dieselben Werte stehen in den Einstellungen unter **Livebild**, sie gelten für alle Kameras.
- Voraussetzung ist, dass die Kamera in Frigate unter `onvif` eingerichtet ist und sich dort schwenken lässt. Die Positionen legst du in der Kamera an.
- Das Livebild kommt etwas verzögert an. Mit kurzem Tippen triffst du deshalb genauer als mit Halten.
- Ob beim Halten durchgehend geschwenkt wird, hängt bei HDMI-CEC vom Fernseher ab. Manche melden eine gehaltene Taste nur einmal, dann bewegt sich die Kamera je Druck einen Schritt.
- Folgt Frigate Objekten automatisch (Autotracking), kann es die Kamera nach dem Schwenken wieder selbst bewegen.
- Ist gerade die Kachel einer anderen Kamera zu sehen, gelten OK und Zurück zuerst für sie.
- Abschalten lässt sich das unter **Livebild → Drehbare Kameras steuern**.

### Vergangene Ereignisse und Aufnahmen

Die Ereignisliste zeigt links, was Frigate erkannt hat, und rechts eine bewegte Vorschau im Zeitraffer. So siehst du meist schon ohne Abspielen, ob sich eine Aufnahme lohnt.

| Was | Fernbedienung und Tastatur | Maus |
| --- | --- | --- |
| Ereignis wählen | Hoch und Runter | darauf zeigen |
| Kamera wechseln | Links und Rechts | Kameranamen anklicken |
| Aufnahme abspielen | OK | Ereignis anklicken |
| Filter: nur Alarme, Objektart | Menütaste ≡, C oder OK lange drücken | Rechtsklick |
| Schließen | Zurück | – |

So öffnest du sie:

- Im Menü des Addons und in der Kameraübersicht, auch unter **Einstellungen → Aufnahmen**.
- Mit einer eigenen Taste, anzulernen unter **Einstellungen → Aufnahmen → Taste für die Liste festlegen …**. Dieselbe Taste schließt die Liste wieder.
- Im Livebild mit OK und **Aufnahmen dieser Kamera**.
- Mit dem Kamera-Knopf, wenn unter **Knopf öffnet** die Ereignisliste gewählt ist.
- Unter **Videos → Video-Add-ons → Frigate Events Overlay**. Dort lässt sich auch nach Kamera und Tag stöbern, allerdings nur mit Standbildern.

Gut zu wissen:

- In Frigate muss die Aufnahme eingeschaltet sein (`record`). Wie lange Aufnahmen bleiben, legt Frigate fest. Ab Werk sind es bei Ereignissen 10 Tage.
- Läuft ein Film, hält er an, solange die Liste offen ist, und geht danach an derselben Stelle weiter.
- Eine Aufnahme wird erst geladen und dann abgespielt, damit das Spulen funktioniert. Lange Ereignisse kommen in Teilen von 3 Minuten nacheinander.
- Die Liste zeigt alle Kameras, auch solche, die von der automatischen Einblendung ausgenommen sind.
- Die Vorschau zeigt bei langen Ereignissen die ersten 100 Sekunden.
- In Frigate selbst ändert das Addon nichts.

### Einstellungen je Kamera, Ruhezeit, Mindestdauer

- **Anzeige → Einstellungen je Kamera …** legt Ecke, Größe, Dauer, Ton, Pause, Mindestdauer und Ruhezeit für einzelne Kameras fest. Alles andere folgt den allgemeinen Einstellungen.
- **Verhalten → Ruhezeit** blendet nachts nichts ein, nur ohne Ton oder nur Personen. Einzelne Kameras können ausgenommen werden.
- **Ereignisse → Mindestdauer** zeigt ein Ereignis erst, wenn ein Objekt so lange zu sehen ist.

### Sofortmeldungen

Frigate meldet Ereignisse über einen WebSocket (`/ws`) von selbst. Lässt ein Reverse-Proxy das nicht durch, fragt das Addon wie bisher regelmäßig ab.

### Befehle für Tasten

```
RunScript(script.service.frigate.overlay,show,einfahrt,20)
RunScript(script.service.frigate.overlay,hide)
RunScript(script.service.frigate.overlay,live,einfahrt)
RunScript(script.service.frigate.overlay,overview)
RunScript(script.service.frigate.overlay,events)
RunScript(script.service.frigate.overlay,events,einfahrt)
RunScript(script.service.frigate.overlay,toggle)
```

`einfahrt` ist der Kameraname aus Frigate, `20` die Dauer in Sekunden. Beispiel für `userdata/keymaps/frigate.xml`:

```xml
<keymap>
  <global>
    <keyboard>
      <f9>RunScript(script.service.frigate.overlay,hide)</f9>
    </keyboard>
  </global>
</keymap>
```

### Aus Home Assistant einblenden

Zum Beispiel, wenn jemand klingelt:

```yaml
action: kodi.call_method
target:
  entity_id: media_player.kodi
data:
  method: JSONRPC.NotifyAll
  sender: script.service.frigate.overlay
  message: show
  data:
    camera: haustuer
    duration: 30
    title: Es klingelt
```

`message: hide` schließt die Einblendung, `message: live` mit `camera` öffnet das Livebild und schließt es beim zweiten Aufruf wieder.

## Eine neue Version veröffentlichen

1. Dateien unter `addons/<addon-id>/` ändern.
2. In der `addon.xml` dieses Addons die Versionsnummer erhöhen, etwa von `1.0.0` auf `1.0.1`.
3. Nach `main` übertragen.

Die GitHub Action testet, baut die ZIP und aktualisiert `zips/`. Kodi prüft etwa alle 24 Stunden auf Updates; sofort geht es über **Aktualisierungen suchen** im Kontextmenü des Repositorys. GitHub liefert neue Dateien manchmal erst nach etwa 5 Minuten aus.

Wird die Versionsnummer vergessen, bricht der Bau mit einem Hinweis ab, denn Kodi würde die Änderung sonst nie bemerken.

**Weiteres Addon aufnehmen:** den Addon-Ordner nach `addons/` legen. Der Ordner muss wie die `id` in seiner `addon.xml` heißen.

Von Hand bauen und testen:

```
python3 -m unittest discover -s tests
python3 tools/build_repo.py
```

## Lizenz

MIT. Inoffizielle Erweiterung, nicht mit dem Frigate-Projekt verbunden.
