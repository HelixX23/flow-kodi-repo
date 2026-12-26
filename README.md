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

### Befehle für Tasten

```
RunScript(script.service.frigate.overlay,show,einfahrt,20)
RunScript(script.service.frigate.overlay,hide)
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

`message: hide` schließt die Einblendung.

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
