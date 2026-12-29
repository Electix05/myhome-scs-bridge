# MyHome SCS Bridge Second Instance – Dokumentation

Diese App bindet eine **zweite MyHome-Anlage** an dasselbe Home Assistant an. Sie ist
dasselbe Programm wie **MyHome SCS Bridge**, mit derselben Version und denselben
Updates. Nur Name, Symbol und drei Voreinstellungen sind anders (Kapitel 2).

Hier steht, was die zweite App betrifft. Alles Übrige – Weboberfläche, Rollläden,
Bus-Scan, Buslast, Fehlersuche – steht in der
[Dokumentation der ersten App](https://github.com/Electix05/myhome-scs-bridge/blob/main/myhome_scs_mqtt/DOCS.md)
und gilt hier genauso. Wo dort `scs_bridge` als Kennung oder MQTT-Topic steht, ist es
hier `scs_second_instance`. Nennt das Änderungsprotokoll ein Kapitel, ist die
Dokumentation der ersten App gemeint.

---

## 1. Einrichten

Lief die zweite Anlage schon über eine lokale Kopie des Add-ons? Dann **Kapitel 3**
statt dieses Kapitels.

1. App installieren. Sie steht im App-Store im selben Bereich wie die erste.
2. Tab **Konfiguration**: `gateway_host` und `gateway_password` der **zweiten** Anlage
   eintragen. Empfehlenswert ist auch `name_prefix`, z. B. `Haus 2`: Dann heißen die
   Geräte „Haus 2 Küche“ statt „Küche“, und die Diagnose-Geräte der beiden Apps heißen
   nicht gleich.
3. Speichern, starten und im Tab **Protokoll** nachsehen. Erwartet wird
   `gateway link is up`.

In der Seitenleiste heißt die Weboberfläche **MyHome Second Instance**. Oben auf der
Seite steht, zu welcher Instanz sie gehört.

## 2. Was voreingestellt ist

| Option | erste App | diese App |
|---|---|---|
| `instance_id` | `scs_bridge` | `scs_second_instance` |
| `mqtt_base_topic` | `scs_bridge` | `scs_second_instance` |
| `devices_file` | `/config/devices.yaml` | `/config/devices_second_instance.yaml` |

Diese Werte halten die beiden Apps auseinander und müssen sich von denen der ersten App
**unterscheiden**. Sonst hielte Home Assistant das Licht `12` beider Häuser für ein und
dasselbe Gerät, und jede App räumte die Geräte der anderen weg. Wird eines der Felder
geleert, setzt Home Assistant wieder den Wert aus der Tabelle ein.

**Die `instance_id` später nicht mehr ändern:** Sie steckt in jeder `unique_id`. Mit
einer neuen legt Home Assistant alle Geräte neu an, und die alten bleiben als „nicht
verfügbar“ zurück.

Intern heißt die App `474ea02f_myhome_scs_bridge_second_instance`. Ihre Gerätedatei
liegt im gleichnamigen Ordner unter `app_configs` (ältere Versionen: `addon_configs`).

## 3. Umzug von einer lokalen Kopie

Für alle, die die zweite Anlage bisher über einen kopierten Add-on-Ordner angebunden
haben. Geräte, Namen, Räume und Verlauf bleiben erhalten: Sie hängen nicht am Add-on,
sondern an der Option `instance_id`. Deshalb müssen die alten Optionen und die alte
Gerätedatei mitkommen.

1. **In der Weboberfläche der alten Kopie auf „Speichern & neu starten“ klicken.**
   Danach steht alles, was sie kennt, in ihrer Gerätedatei, auch die am Bus gefundenen
   Geräte.
2. Optionen der alten Kopie sichern: Tab **Konfiguration** → Menü ⋮ → **In YAML
   bearbeiten**, alles kopieren.
3. Alte Kopie **stoppen**, dann **Beim Systemstart starten** und **Watchdog** ausschalten.
   Nie beide zugleich laufen lassen: Sie würden dieselben Geräte melden und jeden Befehl
   doppelt senden.
4. Diese App installieren und **einmal starten, ohne etwas einzutragen.** Dabei legt
   Home Assistant ihren Ordner an, und sie beendet sich gleich wieder mit
   `No gateway host configured`. Das ist an dieser Stelle richtig so.
5. Die Gerätedatei kopieren, mit *Samba share* oder *Terminal & SSH*. Beide Ordner
   liegen unter `app_configs` (ältere Versionen: `addon_configs`):
   - von: `local_<Name der Kopie>`, z. B. `local_myhome_scs_bridge_2`
   - nach: `474ea02f_myhome_scs_bridge_second_instance`

   Der Dateiname bleibt, wie er in der alten Option `devices_file` steht, z. B.
   `devices_haus2.yaml`.
6. Bei dieser App: Tab **Konfiguration** → Menü ⋮ → **In YAML bearbeiten**, die
   gesicherten Optionen einfügen und speichern. `instance_id`, `mqtt_base_topic` und
   `devices_file` müssen danach **die Werte der alten Kopie** haben, nicht die aus
   Kapitel 2. Fehlt eine der drei in den gesicherten Optionen, stand sie auf dem
   Standard der ersten App (Tabelle in Kapitel 2) und gehört so ergänzt.
7. Starten. Im Protokoll steht `gateway link is up`, und in Home Assistant sind
   dieselben Geräte mit ihrem Verlauf wieder da.

**Steht über der Geräteliste, dass viele Geräte entfernt würden?** Dann nichts
bestätigen. Meist fehlt die Gerätedatei im neuen Ordner, oder `devices_file` nennt einen
anderen Namen. Stoppen, berichtigen, neu starten.

**Schon mit den Voreinstellungen gestartet?** Dann ist nichts verloren, Geräte der zweiten
Anlage sind nur doppelt da. Diese App stoppen und ab Schritt 1 umziehen; Schritt 4
entfällt. Danach stehen die überzähligen Geräte auf „Nicht verfügbar“: unter
*Einstellungen → Geräte & Dienste → Geräte* im Auswahlmodus markieren und mit
**Ausgewählte löschen** entfernen.

**Die Liste der ausgeblendeten Adressen zieht nicht mit um.** Taucht ein früher
gelöschtes Gerät wieder auf, die Zeile einfach noch einmal löschen und speichern.

**Zurück:** diese App stoppen, die alte Kopie wieder starten. **Aufräumen** erst, wenn
alles ein paar Tage läuft: die alte Kopie deinstallieren und ihren Ordner unter
`local_apps` (ältere Versionen: `addons`) löschen.

## 4. Gut zu wissen

- **Zwei Gateways, ein Broker:** Jede App hält zwei Sitzungen zu ihrem eigenen Gateway.
  Beide benutzen denselben MQTT-Broker.
- **Nicht beide auf dasselbe Gateway richten.** Ein MH201 nimmt höchstens vier
  Sitzungen an und wäre damit voll.
- **Updates** erscheinen für jede App einzeln. Beide am besten zusammen aktualisieren.
- **Eine dritte Anlage** braucht eine lokale Kopie, siehe Kapitel 6 in der Dokumentation
  der ersten App.
