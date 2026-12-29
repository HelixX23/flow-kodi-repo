# HelixX23 Kodi-Repository

Kodi-Addons mit automatischen Updates. Läuft ab Kodi 19 (Matrix), die Skins ab Kodi 21 (Omega).

| Addon | Zweck |
| --- | --- |
| **Frigate Overlay** | Blendet Überwachungskameras ein, sobald [Frigate](https://frigate.video) etwas erkennt |
| **Home Assistant Szenen** | Aktiviert eine Kino-Szene in [Home Assistant](https://www.home-assistant.io) mit einem langen Tastendruck |
| **Solcast · Solarprognose** | Zeigt die PV-Prognose für eine oder zwei Dachflächen im Tagesverlauf und für sieben Tage, ab Kodi 20 |
| **Fotorahmen für Immich** | Bildschirmschoner mit den Fotos aus einem Album in [Immich](https://immich.app) |
| **Nachtblau** | Skin mit dem Wetter auf der Startseite, ab Kodi 21 |
| **Zuhause** | Skin mit 84 Gartenmotiven, eigenen Fotos und optionaler Solcast-Prognose auf der Startseite, ab Kodi 21 |

## In Kodi installieren

1. Die Datei [`repository.helixx23-1.0.1.zip`](https://github.com/HelixX23/flow-kodi-repo/raw/main/repository.helixx23-1.0.1.zip) herunterladen und auf das Kodi-Gerät kopieren.
2. In Kodi unter **Einstellungen → System → Addons** die Option **Unbekannte Quellen** einschalten.
3. **Addons → Aus ZIP-Datei installieren** wählen und die ZIP öffnen.
4. **Addons → Aus Repository installieren → HelixX23 Repository → Programm-Addons → Frigate Overlay** installieren.
5. In den Einstellungen des Addons die Frigate-Adresse eintragen und **Verbindung testen** wählen. Klappt etwas nicht, steht dort, [woran es liegt](#verbindung-testen).

Ab dann holt Kodi neue Versionen von selbst.

**Wichtig:** Installiere das Addon aus dem Repository, nicht direkt aus seiner eigenen ZIP. Kodi aktualisiert ein Addon nur aus der Quelle, aus der es stammt, und eine ZIP hat keine. Ist das Addon schon aus der ZIP installiert, öffne es über das Repository und wähle **Installieren**, dann **Ja** und bei der Frage nach den Einstellungen **Nein**. Fehlt es danach in der Liste der installierten Addons, wähle im Repository noch einmal **Installieren**. Die Einstellungen bleiben erhalten.

**Ohne Dateikopieren:** Ist unter *Settings → Pages* die Veröffentlichung aus `main` / `(root)` eingeschaltet, kannst du in Kodis Dateimanager `https://helixx23.github.io/flow-kodi-repo/` als Quelle hinzufügen und die ZIP von dort installieren.

## Frigate Overlay

![Ein Film läuft auf dem Fernseher, oben rechts meldet das Addon eine Person an der Haustür](addons/script.service.frigate.overlay/resources/screenshot-01.jpg)

Benötigt Frigate 0.14 oder neuer.

| Adresse | Anmeldung |
| --- | --- |
| `192.168.1.10:5000` | keine, nur im eigenen Netz verwenden |
| `https://192.168.1.10:8971` | Benutzername und Passwort. Bei Frigates eigenem Zertifikat **TLS-Zertifikat prüfen** ausschalten |

Kodi speichert das Passwort unverschlüsselt. Lege dafür am besten einen eigenen Frigate-Benutzer mit der Rolle `viewer` an. Nur wer [Kameras vom Fernseher aus schalten](#kameras-schalten-und-systemstatus) möchte, braucht die Rolle `admin`.

Kodi kann nur ein Video gleichzeitig abspielen. Die Kachel zeigt deshalb Einzelbilder (1 bis 5 pro Sekunde) ohne Ton.

### Verbindung testen

**Verbindung testen** steht in den Einstellungen und im Menü des Addons. Es prüft der Reihe nach, was für eine Verbindung nötig ist, und hört beim ersten Fehler auf. Dazu nennt es die Ursache und einen Tipp.

| Schritt | Was dabei auffällt |
| --- | --- |
| Name | Der Rechnername ist im Netz nicht bekannt |
| Netzwerk | Der Rechner ist aus, der Port ist zu oder von einer Firewall gesperrt, das Gerät steht in einem anderen Netz |
| Verschlüsselung | Das Zertifikat wird nicht anerkannt, `http` und `https` sind vertauscht |
| Frigate | Frigate startet noch, oder es antwortet etwas anderes |
| Anmeldung | Benutzername oder Passwort fehlt oder ist falsch, Frigate sperrt nach vielen Fehlversuchen |
| Kameras | Frigate bekommt von einer Kamera kein Bild |
| Ereignisse | Die Frigate-Version ist zu alt |
| Sofortmeldungen | Ein Reverse-Proxy lässt den WebSocket nicht durch |
| Livebild | Port `8554` ist zu, einer Kamera fehlt der Livestream oder er startet nicht |

Kameras, Sofortmeldungen und Livebild sind bei einem Problem gelb markiert, denn der Rest funktioniert trotzdem. Antwortet Frigate auf seinem anderen Port, nennt der Tipp gleich die passende Adresse. Auch die Fehlermeldungen in den Listen und Menüs führen über **Genauer prüfen** hierher, ebenso der Befehl `RunScript(script.service.frigate.overlay,check)`. Technische Einzelheiten stehen in Kodis Protokoll unter `Verbindungstest`.

### Das Addon öffnen

Kodi führt das Addon an zwei Stellen, und beide führen zu den Kameras:

- **Videos → Video-Add-ons → Frigate Overlay** öffnet die Startseite.
- **Addons → Programm-Addons → Frigate Overlay** öffnet ein kleines Menü. Dort lässt sich zusätzlich eine Kamera als Kachel einblenden, die automatische Einblendung ausschalten und die Verbindung testen. **Aufnahmen, Exporte und mehr …** führt von dort zur Startseite.

| Auf der Startseite | Was es zeigt |
| --- | --- |
| Kameraübersicht | alle Kameras nebeneinander, laufend aktualisiert |
| Livebilder | jede Kamera mit ihrem aktuellen Bild, OK öffnet das Livebild |
| Ereignisliste mit bewegter Vorschau | was Frigate erkannt hat, siehe [Vergangene Ereignisse](#vergangene-ereignisse-und-aufnahmen) |
| Ereignisse nach Kamera und Tag | dieselben Ereignisse zum Stöbern, mit Standbildern |
| Durchgehende Aufnahmen | auch die Zeit zwischen den Ereignissen, siehe [Durchgehende Aufnahmen](#durchgehende-aufnahmen) |
| Gesicherte Aufnahmen (Exporte) | was Frigate dauerhaft aufbewahrt |
| Suche | findet Ereignisse nach einer Beschreibung wie „rotes Auto“ |
| Kameras schalten, Systemstatus | siehe [Kameras schalten und Systemstatus](#kameras-schalten-und-systemstatus) |

**Durchgehende Aufnahmen** und **Suche** erscheinen nur, wenn sie in Frigate eingeschaltet sind.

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

Die **Kameraübersicht** zeigt alle Kameras mit laufend aktualisierten Bildern, bis zu 12 je Seite. OK öffnet das Livebild. Gibt es keines, erscheint die Kamera als großes Bild, Links und Rechts blättern dann weiter. Du findest die Übersicht auch im Menü des Addons, unter **Video-Add-ons** und im Menü des Livebilds.

- Andere Oberflächen: In Estuary MOD V2 und Embuary sitzt der Knopf ebenfalls fertig in der Leiste. Bei allen übrigen steht er zunächst darüber, dann bitte einmal platzieren. Kodi merkt sich den Platz je Oberfläche.
- Der Skin **Nachtblau** bringt seinen eigenen Kamera-Knopf mit. Das Addon setzt dort keinen zweiten ein.
- Belegt eine Oberfläche die Taste Runter in der Leiste selbst, wähle **Pfeil nach oben**.
- **Birdseye** ist die Gesamtansicht von Frigate. Dafür muss dort unter `birdseye` die Zeile `restream: true` stehen. Ab Werk zeigt Birdseye nur Kameras, auf denen gerade etwas passiert, mit `mode: continuous` immer alle.
- Fehlt für die gewählte Kamera oder Birdseye das Livebild, sagt das Addon Bescheid und öffnet die Übersicht.

### Livebild

Voraussetzung ist ein Livestream in Frigate: Die Kamera muss unter `go2rtc` eingetragen und Port `8554` vom Kodi-Gerät aus erreichbar sein. Fehlt der Stream, zeigt das Addon stattdessen ein großes Bild und hält den Film nur an. Dieses Verhalten lässt sich unter **Art** auch fest einstellen, zum Beispiel, wenn ein Streaming-Addon seine Videos nicht an derselben Stelle fortsetzen kann.

In einer Ecke steht, ob der Stream wirklich läuft:

| Anzeige | Bedeutung |
| --- | --- |
| grün, `15 FPS` | So viele Bilder pro Sekunde kommen an. |
| gelb, `6 FPS` | Der Stream stockt, meist wegen des Netzes. |
| rot, `Kein neues Bild seit 8 s` | Das Bild steht. Kommt nichts mehr, bricht Kodi nach etwa 40 Sekunden ab. Das Addon sagt dann Bescheid, und der Film geht weiter. |

- Das Addon beobachtet dafür das Bild selbst. Gibt dein Gerät es nicht heraus, richtet es sich nach Kodis Abspielzeit. Weil die auch bei laufendem Bild kurz stehen bleiben kann, kommt die rote Meldung dann erst nach 10 statt nach 3 Sekunden.
- Die Bildrate stammt von Kodi. Ändert die Kamera sie mittendrin, zum Beispiel nachts, stimmt die Zahl erst nach erneutem Öffnen.
- Birdseye schickt ohne Bewegung je nach Einstellung in Frigate keine neuen Bilder. Die rote Meldung ist dort also nicht unbedingt ein Fehler.
- Unter **Livebild → Streamanzeige** lässt sie sich auf Warnungen beschränken oder ausschalten, unter **Ecke der Streamanzeige** verschieben.

**Kein Ton?** Starte zuerst Kodi neu. Bleibt es still, obwohl du dieselbe Kamera in der Frigate-Oberfläche hörst, kann es an der Abtastrate liegen: Nicht jedes Gerät gibt 8 oder 16 kHz wieder. Stell den Ton in der Kamera dann auf 48 oder 32 kHz.

### Drehbare Kameras

Im Livebild einer drehbaren Kamera steuern die Tasten die Kamera. Bei fest montierten Kameras öffnet OK nur ein kleines Menü mit den Ereignissen und durchgehenden Aufnahmen dieser Kamera.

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
| Menü: sichern, als gesehen markieren, KI-Beschreibung, Filter | Menütaste ≡, C oder OK lange drücken | Rechtsklick |
| Schließen | Zurück | – |

So öffnest du sie:

- Im Menü des Addons und in der Kameraübersicht, auch unter **Einstellungen → Aufnahmen**.
- Mit einer eigenen Taste, anzulernen unter **Einstellungen → Aufnahmen → Taste für die Liste festlegen …**. Dieselbe Taste schließt die Liste wieder.
- Im Livebild mit OK und **Aufnahmen dieser Kamera**.
- Mit dem Kamera-Knopf, wenn unter **Knopf öffnet** die Ereignisliste gewählt ist.
- Unter **Videos → Video-Add-ons → Frigate Overlay**. Dort lässt sich unter **Ereignisse nach Kamera und Tag** auch stöbern, allerdings nur mit Standbildern.

Gut zu wissen:

- In Frigate muss die Aufnahme eingeschaltet sein (`record`). Wie lange Aufnahmen bleiben, legt Frigate fest. Ab Werk sind es bei Ereignissen 10 Tage.
- Läuft ein Film, hält er an, solange die Liste offen ist, und geht danach an derselben Stelle weiter.
- Eine Aufnahme wird erst geladen und dann abgespielt, damit das Spulen funktioniert. Lange Ereignisse kommen in Teilen von 3 Minuten nacheinander.
- Die Liste zeigt alle Kameras, auch solche, die von der automatischen Einblendung ausgenommen sind.
- Die Vorschau zeigt bei langen Ereignissen die ersten 100 Sekunden.
- Das Addon löscht in Frigate nie etwas.

**Gesehen und neu:** Abgespielte Ereignisse gelten in Frigate als gesehen und erscheinen in der Liste grau. Im Menü der Liste lässt sich das für einzelne oder alle angezeigten Ereignisse ändern, und **Gesehene Ereignisse** blendet sie aus. Unter **Einstellungen → Aufnahmen** ist beides fest einstellbar. Neuere Frigate-Versionen merken sich das für jeden Benutzer getrennt. Soll es in der Frigate-Oberfläche und in Kodi gleich aussehen, melde dich an beiden Stellen mit demselben Benutzer an.

**Dauerhaft sichern:** Frigate löscht alte Aufnahmen von selbst. **Aufnahme dauerhaft sichern** im Menü der Liste legt eine Kopie unter **Exporte** ab, die bleibt, bis du sie in Frigate löschst.

**KI-Beschreibung:** Hat Frigate ein Ereignis mit generativer KI zusammengefasst, steht der Titel unter der Vorschau und der ganze Text im Menü unter **KI-Beschreibung lesen**. Ein Dreieck davor heißt, dass die KI den Vorgang für verdächtig hält. Einzurichten ist das in Frigate (`genai` und `review`).

**Suche:** Voraussetzung ist die semantische Suche in Frigate (`semantic_search`). Frigate vergleicht Bild und Beschreibung, deshalb stehen die ähnlichsten Treffer oben, auch wenn sie nicht genau passen.

### Durchgehende Aufnahmen

Nimmt Frigate rund um die Uhr oder bei jeder Bewegung auf, zeigt diese Ansicht auch, was zwischen den Ereignissen geschah. Auf der Startseite wählst du Kamera, Tag und Stunde, danach erscheint eine Liste in Abschnitten von fünf Minuten mit bewegter Vorschau.

- OK spielt den Abschnitt ab, Links und Rechts wechseln die Kamera und behalten die Uhrzeit.
- Die Menütaste springt zu einem anderen Tag oder einer anderen Uhrzeit und sichert den Abschnitt dauerhaft.
- Aus dem Livebild kommst du mit OK und **Durchgehende Aufnahme dieser Kamera** zur letzten Stunde.
- Fehlen Abschnitte, hat Frigate in dieser Zeit nichts aufgenommen oder die Aufnahme bereits gelöscht. Wie lange sie bleibt, steht in Frigate unter `record`.

### Kameras schalten und Systemstatus

**Kameras schalten** schaltet je Kamera, was Frigate dafür anbietet: die Kamera selbst, Objekterkennung, Aufnahme, Schnappschüsse, Geräuscherkennung, Alarme, Erkennungen und automatisches Verfolgen. Sind in Frigate Profile angelegt, etwa „Zuhause“ und „Unterwegs“, lassen sie sich hier wechseln.

- Vor dem Ausschalten fragt das Addon immer nach.
- Das Schalten braucht einen Frigate-Benutzer mit der Rolle `admin`. Ein `viewer` bekommt nur einen Hinweis, alles andere im Addon funktioniert für ihn. Über Port `5000` gibt es keine Anmeldung, dort darf jeder schalten.
- Nach einem Neustart gilt in Frigate je nach Version wieder, was in der Konfiguration steht.

**Systemstatus** zeigt Version, Auslastung, freien Speicher und ob jede Kamera ein Bild liefert.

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
RunScript(script.service.frigate.overlay,bar)
RunScript(script.service.frigate.overlay,events)
RunScript(script.service.frigate.overlay,events,einfahrt)
RunScript(script.service.frigate.overlay,recordings,einfahrt)
RunScript(script.service.frigate.overlay,search,rotes Auto)
RunScript(script.service.frigate.overlay,exports)
RunScript(script.service.frigate.overlay,switches)
RunScript(script.service.frigate.overlay,status)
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

## Home Assistant Szenen

Ein langer Druck auf **Play/Pause** aktiviert deine Kino-Szene, auch mitten im Film. Ein kurzer Druck hält den Film wie gewohnt an. Von allein schaltet das Addon ab Werk nichts, und in Home Assistant brauchst du keine Automation.

### Einrichten

1. Das Addon im Repository unter **Programm-Addons** installieren und seine Einstellungen öffnen.
2. **Verbindung → Adresse** eintragen, zum Beispiel `192.168.1.10`. Ohne Port gilt `8123`.
3. **Anmelden …** wählen und Benutzername und Passwort aus Home Assistant eingeben. Das Addon legt damit einen Zugangstoken an und speichert nur ihn, nicht das Passwort. Ein von Hand erstellter Token lässt sich ebenso eintragen.
4. **Kino → Kino-Szene wählen …** zeigt alle Szenen zur Auswahl.

Kodi speichert den Token unverschlüsselt. Lege dafür am besten in Home Assistant einen eigenen Benutzer ohne Administratorrechte an. Ein Token lässt sich dort im Profil dieses Benutzers unter **Sicherheit** jederzeit widerrufen.

### Taste ändern

Unter **Fernbedienung → Taste wählen …**:

| Taste | Gilt | Bisherige Aufgabe des langen Drucks |
| --- | --- | --- |
| Play/Pause lang (Vorgabe) | überall | Informationen zum gewählten Eintrag |
| Menütaste lang | überall | Wiedergabemenü |
| OK lang | nur im Film | Pause |
| Andere Taste | überall | wird angelernt |

- Reagiert Play/Pause auf deinem Gerät im Film nicht auf langes Drücken, nimm die Menütaste oder OK. Android leitet Play/Pause während der Wiedergabe auf einem Umweg an Kodi weiter, die beiden anderen Tasten kommen direkt an.
- Mit den Tasten der Kamerakachel von Frigate Overlay gibt es keine Überschneidung, denn die reagiert nur auf kurzes Drücken.
- Ist die Taste schon in einer anderen Belegungsdatei vergeben, fragt das Addon nach.
- Vor dem Deinstallieren bitte **Keine Taste** wählen, sonst bleibt sie belegt.
- Auch das Addon selbst schaltet die Szene, wenn du es öffnest. Es lässt sich daher als Favorit ablegen.

### Normales Licht danach

Ab Werk ausgeschaltet. Wähle unter **Normales Licht** eine zweite Szene und dann, wann sie kommen soll:

- **Mit derselben Taste:** Der nächste lange Druck bringt das normale Licht zurück.
- **Mit derselben Taste und nach dem Film:** Es kommt zusätzlich etwa 15 Sekunden nach dem Ende von selbst. Das gilt nur, wenn die Kino-Szene in den letzten 6 Stunden aktiviert wurde und danach nicht schon das normale Licht.

Der **Übergang** ist bis 30 Minuten einstellbar, vorgegeben sind 2 Minuten. Er wirkt nur bei Lampen, die Übergänge beherrschen, zum Beispiel von Philips Hue. Hue-Szenen vom Typ „Tageslichtszene“ übernehmen ihn nicht.

### Befehle für Tasten und Skins

```
RunScript(script.homeassistant.scene)
RunScript(script.homeassistant.scene,cinema)
RunScript(script.homeassistant.scene,normal)
```

Ohne Zusatz entscheidet das Addon wie bei der Taste.

## Solcast · Solarprognose

![Beispieldaten für Südost und Südwest mit Tageskurven und Sieben-Tage-Prognose](addons/script.solcast/resources/screenshot.jpg)

Ab Kodi 20 unter **HelixX23 Repository → Programm-Addons → Solcast · Solarprognose**. Seit Version 1.2.0 genügt der API-Schlüssel aus dem [Solcast Toolkit](https://toolkit.solcast.com.au/). Kodi erkennt bis zu zwei eigene PV-Anlagen. Vorhandene manuelle IDs haben Vorrang. Leere beide ID-Felder, um zur automatischen Erkennung zu wechseln. Mit **OK → Anlagen neu einlesen** aktualisierst du die Anlagenliste. Kodi kann den Schlüssel im lokalen Profil im Klartext speichern.

Unter **Einstellungen → Konto und Anlagen → Anlagen anzeigen** siehst du die Zuordnung zu Solcast-Name, Azimut und ID-Endung. Fehlen Details, wähle **Verbindung testen**. Die **Verbindungsdiagnose** zeigt die letzten Abrufe und gibt bei Fehlern konkrete Hinweise. Übernimm den API-Schlüssel und manuelle IDs mit allen Bindestrichen.

Ab Version 1.5.0 kannst du unter **Einstellungen → Konto und Anlagen → API-Schlüssel anzeigen und bearbeiten** einzelne Zeichen des gespeicherten Schlüssels korrigieren. Wähle **Übernehmen** und speichere die Einstellungen mit **OK**. Das Schlüsselfeld bleibt im Menü verdeckt.

Bei vertauschten Dachflächen kannst du **Anlage 1 und 2 tauschen** aktivieren und mit **OK** speichern. Die Datenquellen wechseln lokal die Seite. Namen und Farben bleiben gleich. Der Tausch kostet keine API-Anfrage.

Das [Solcast-Hobbykonto](https://docs.solcast.com.au/docs/section/rooftop-sites-hobbyist) erlaubt bis zu zehn Anfragen je UTC-Tag für alle Geräte und Apps zusammen. Unter **API-Limit** legst du fest, wie viele davon dieses Kodi-Profil nutzen darf. Die Vorgabe ist 10, bei 0 pausieren alle Abrufe. Mit zwei Dachflächen kostet eine Runde zwei Anfragen. Bei der Ersteinrichtung können Prognose und Rückblick zusammen vier Anfragen verbrauchen.

**Links und rechts** wechseln den Tag, **hoch und runter** die Dachfläche. **OK** öffnet das Menü mit Datenstand, manuellem Abruf und Einstellungen. Die Werte sind Solcast-Schätzungen. [Einrichtung, Zeitplan und Bedienung](addons/script.solcast/README.md)

## Fotorahmen für Immich

![Der Bildschirmschoner zeigt ein Foto, unten stehen Uhrzeit, Datum, Aufnahmeort und Aufnahmedatum](addons/screensaver.immich.photos/resources/screenshot-01.jpg)

Benötigt Immich 2 oder neuer. Welche Fotos auf dem Fernseher erscheinen, bestimmst du in Immich mit einem Album.

### Einrichten

1. In Immich ein Album anlegen, zum Beispiel **Fernseher**, und die gewünschten Fotos hinzufügen.
2. **Addons → Aus Repository installieren → HelixX23 Repository → Aussehen und Verhalten → Bildschirmschoner → Fotorahmen für Immich** installieren und die Einstellungen des Addons öffnen.
3. **Adresse von Immich** eintragen, zum Beispiel `192.168.1.10`. Ohne Port gilt `2283`.
4. **Anmelden …** wählen und E-Mail und Passwort aus Immich eingeben. Danach erscheint die Liste der Alben.
5. Das Album auswählen und die Frage nach dem Bildschirmschoner mit **Ja** beantworten.

Wann er anspringt, steht in Kodi unter **Einstellungen → Benutzeroberfläche → Bildschirmschoner**. Zum Ausprobieren gibt es im Addon **Jetzt starten**. Jede Taste beendet ihn.

### Fotos auswählen

- Fotos, die du in Immich in das Album legst oder daraus entfernst, übernimmt der Bildschirmschoner spätestens nach 15 Minuten und bei jedem Start.
- Mehrere Alben lassen sich zusammen auswählen, auch solche, die andere mit dir geteilt haben. Videos werden übersprungen.
- Die **Reihenfolge** ist zufällig oder nach Aufnahmedatum. Zufällig heißt: Jedes Foto kommt einmal, bevor sich eines wiederholt.

### Anzeige

- Jedes Foto ist ganz zu sehen, vor einem unscharfen Hintergrund in seinen Farben. Mit **Querformat füllt den Bildschirm** werden Fotos im Querformat stattdessen am Rand beschnitten.
- Uhrzeit und Datum, Aufnahmedatum und Aufnahmeort lassen sich einzeln ausschalten. Sie wechseln alle paar Minuten die Seite, damit nichts einbrennt.
- Geladen werden die verkleinerten Vorschaubilder von Immich, nicht die Originale. Auf dem Gerät liegen höchstens die letzten 12, und nach dem Beenden werden sie gelöscht.
- Fällt der Server aus, laufen die zuletzt gezeigten Fotos weiter.

### Zugang

Beim Anmelden legt das Addon in Immich einen eigenen API-Schlüssel an, der nur Alben und Fotos lesen darf. Gespeichert wird nur dieser Schlüssel, unverschlüsselt, das Passwort nicht. In Immich lässt er sich in den Kontoeinstellungen unter **API-Schlüssel** jederzeit löschen.

Ist die Anmeldung mit Passwort in Immich ausgeschaltet, lege den Schlüssel dort selbst an und trage ihn ein. Er braucht die Rechte `album.read`, `asset.read` und `asset.view`.

## Nachtblau (Skin)

![Startseite mit Wetter, schwarzem Sportwagen vor verschneiten Bergen, Kameras und Lichtszenen](addons/skin.nachtblau/resources/screenshot-01.jpg)

Benötigt Kodi 21 (Omega) oder neuer. Startseite, Filmansicht und Playerleiste sind neu gestaltet, alles andere funktioniert wie in Kodis Standard-Skin Estuary.

### Einrichten

1. **Addons → Aus Repository installieren → HelixX23 Repository → Aussehen und Verhalten → Skins → Nachtblau** installieren und die Frage nach dem Umschalten bestätigen.
2. Unter **Einstellungen → Dienste → Wetter** ein Wetter-Addon wählen, zum Beispiel Gismeteo. Ohne Wetter-Addon zeigt die Startseite eine große Uhr.

Zurück zum bisherigen Skin geht es jederzeit unter **Einstellungen → Benutzeroberfläche → Skin**.

### Startseite

- Das Hintergrundbild richtet sich nach Wetter und Tageszeit. Für klar, leicht und stark bewölkt, Regen, Schnee, Nebel und Gewitter gibt es je ein Bild für Tag, Abend und Nacht. Das Abendbild erscheint in der Stunde des Sonnenaufgangs und des Sonnenuntergangs.
- **Weiterschauen** zeigt den zuletzt angefangenen Film und die zuletzt angefangene Folge.
- **Kameras** erscheinen, wenn Frigate Overlay ab Version 1.8.4 eingerichtet ist. OK öffnet das Livebild. Ohne Kamerabilder, etwa weil Frigate nicht erreichbar ist, füllen deine **Favoriten** den Platz, und ohne Favoriten neu hinzugefügte Filme.
- **Licht** erscheint, wenn Home Assistant Szenen installiert ist.
- OK auf der Vorhersage öffnet die ausführliche Wetterseite.

In der Playerleiste gibt es Knöpfe für Kameras und Licht.

### Einstellungen

Unter **Einstellungen → Benutzeroberfläche → Skin → Skin konfigurieren** lassen sich Kameras und Licht ausblenden, Videos und Bilder ins Menü aufnehmen und Schnee und Regen bewegen. Die Bewegung ist ab Werk aus, damit auch kleine Geräte flüssig bleiben.

## Zuhause (Skin)

![Winterabend in der Gartenansicht mit Wetter und Solarprognose für zwei Dachflächen, Beispieldaten](addons/skin.zuhause/resources/screenshot-01.jpg)

**Zuhause** zeigt ab Kodi 21 (Omega) die Wettervorhersage und auf Wunsch die Solarprognose. Der Skin kommt ohne Frigate und Home Assistant aus. Deine Favoriten erreichst du über den Stern im Seitenmenü.

### Installieren und aktualisieren

Unter **Addons → Aus Repository installieren → HelixX23 Repository → Aussehen und Verhalten → Skins → Zuhause** findest du den Skin. Unter **Einstellungen → Benutzeroberfläche → Skin** kannst du jederzeit den Skin wechseln.

- **Zuhause 1.0.0** aus dem HelixX23 Repository kannst du direkt auf die aktuelle Version aktualisieren. Die Add-on-ID `skin.zuhause` und die Einstellungen für Hausbilder bleiben gleich. Eine Deinstallation ist nicht nötig.
- **Zuhause – Vorschau** war eine separate Installation. Ihre Funktionen sind jetzt in **Zuhause** enthalten. Wenn du bisher nur die Vorschau genutzt hast, installiere **Zuhause** und wähle es als aktiven Skin aus. Die Einstellungen der Vorschau werden nicht automatisch übernommen.

### Videolisten

Ab Version 1.1.2 verwendet Zuhause bevorzugt **WideList**, wenn Kodi für eine neue Videoseite eine Listenansicht anfordert. Die **Posterwand** bleibt im Ansichtsmenü verfügbar. Eine bereits gespeicherte Ansicht oder eine vom Video-Add-on vorgegebene Ansicht hat Vorrang.

### Hausbilder und Wetter

Richte unter **Einstellungen → Dienste → Wetter** ein Wetter-Add-on ein. Die Gartenansicht wählt automatisch eines von 84 Bildern für vier Jahreszeiten, sieben Wetterlagen und drei Tageszeiten. Fehlt der Wettercode, siehst du das Motiv für klaren Himmel zur jeweiligen Jahres- und Tageszeit.

Unter **Skin konfigurieren → Hausbilder** sind **Bilder nach Jahreszeit wechseln** und **Bild an Wetter und Tageszeit anpassen** ab Werk eingeschaltet. Lass beide aktiv und das Panorama ausgeschaltet, um die Wetterbilder zu sehen. Ein eigenes Foto für die aktuelle Jahreszeit hat Vorrang. Am besten passt ein Bild im Querformat 16:9 mit dem Hauptmotiv in der Mitte.

Die Jahreszeit wechselt am 1. März, 1. Juni, 1. September und 1. Dezember nach dem Datum des Kodi-Geräts. Die Zuordnungen lassen sich zurücksetzen, die Bilddateien bleiben erhalten.

### Solarprognose

Installiere **Solcast · Solarprognose** ab Version **1.1.0** und [richte deine Dachflächen ein](addons/script.solcast/README.md#erste-einrichtung). Das Add-on ist optional. Die Leiste unter dem Wetter nutzt die gespeicherten Prognosen ohne zusätzliche API-Abfragen. Drücke im Seitenmenü **Rechts** oder beim Wetter **Runter** und dann **OK** für die Sieben-Tage-Ansicht.

Mit **Solcast 1.6.0** wechselt die Startseite bei Sonnenuntergang automatisch zur Prognose für morgen. Die Kurven und die Leistungsspitze gehören dann ebenfalls zu morgen. Darunter siehst du den erwarteten Ertrag für übermorgen. [Umschaltung und Ersatzzeit bei fehlenden Wetterdaten](addons/script.solcast/README.md#auf-der-startseite-von-zuhause)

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

MIT mit Ausnahme der Skins und der in Solcast verwendeten Schriften [DM Sans](addons/script.solcast/resources/OFL-DM-Sans.txt) und [Inter](addons/script.solcast/resources/OFL-Inter.txt) unter der SIL Open Font License. [Nachtblau](addons/skin.nachtblau/LICENSE.md) und [Zuhause](addons/skin.zuhause/LICENSE.md) beruhen auf Estuary und stehen unter CC BY-SA 4.0 und GPL 2.0. Inoffizielle Erweiterungen, weder mit Frigate noch mit Home Assistant, Immich, Solcast, Kodi oder Nissan verbunden.
