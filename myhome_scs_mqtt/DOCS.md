# MyHome SCS Bridge – Dokumentation

Das Add-on verbindet sich mit dem OpenWebNet-Gateway einer BTicino/Legrand-
MyHome-Anlage und spiegelt den SCS-Bus auf MQTT. Home Assistant legt die Geräte
über MQTT Discovery selbst an.

```
SCS-Bus ──► Gateway (F461, MH201, F454, F455, MyHOMEServer1 …)
                │  TCP 20000, OpenWebNet, zwei Sitzungen
                ▼
        MyHome SCS Bridge  ──►  MQTT-Broker  ──►  Home Assistant
```

---

## 1. Installation

Voraussetzungen: Home Assistant mit Supervisor (in der Regel Home Assistant OS),
das Add-on **Mosquitto broker** mit der **MQTT**-Integration, ein
OpenWebNet-Gateway im Netzwerk und ein Gerät mit `amd64` oder `aarch64`.

### 1.1 Über das Repository

1. *Einstellungen → Apps → App-Store* (ältere Versionen: *Add-ons →
   Add-on-Store*) → Menü ⋮ → **Repositories**.
2. `https://github.com/Electix05/myhome-scs-bridge` eintragen – genau so, ohne `/`
   am Ende – und **Hinzufügen**.
3. Im Store erscheint der Bereich **MyHome SCS Bridge** mit dem Add-on. Falls
   nicht: Menü ⋮ → **Nach Updates suchen**. Die zweite App darin, **MyHome SCS
   Bridge Second Instance**, braucht nur, wer eine zweite Anlage anbindet
   (Kapitel 6).
4. **Installieren.** Das Add-on wird auf dem Gerät gebaut. Dafür braucht Home
   Assistant Internet: Es lädt das Basis-Image
   `ghcr.io/home-assistant/base:3.22` und die fertigen Python-Pakete
   (`paho-mqtt`, `PyYAML`). Kompiliert wird nichts.
5. Tab **Konfiguration**: mindestens `gateway_host` (IP des Gateways, z. B.
   `192.0.2.10`) und `gateway_password` eintragen, speichern.
6. **Starten** und den Tab **Protokoll** öffnen. Erwartet werden u. a.
   `MyHome SCS Bridge 1.28.1 starting`, `MQTT connected` und
   `gateway link is up`.

Bleibt `gateway_host` leer, beendet sich das Add-on sofort mit
`No gateway host configured - set 'gateway_host' in the add-on options`.

Neue Versionen zeigt Home Assistant danach selbst als Update an. Intern heißt das
Add-on `474ea02f_myhome_scs_bridge`; seine Gerätedatei liegt auf dem Host in
`/addon_configs/474ea02f_myhome_scs_bridge/`.

**Ordnernamen in neueren Versionen:** *Terminal & SSH* und *Samba share* nennen
`/addon_configs` jetzt `/app_configs` und `/addons` jetzt `/local_apps`. Es sind
dieselben Ordner; dieses Handbuch verwendet die alten Namen.

### 1.2 Beim ersten Start

- **Geräte:** Das Add-on startet mit einer leeren Gerätedatei und scannt den Bus
  beim ersten Start selbst (`scan_on_start`). Was es findet, erscheint in Home
  Assistant und in der Weboberfläche (Kapitel 3) mit dem Kennzeichen „neu“. Dort
  Namen vergeben und speichern. Taster findet ein Scan nicht – sie melden sich
  erst beim Drücken. Szenario-Module legt das Add-on nicht selbst an: Taste
  drücken, die Adresse im Bus-Mitschnitt ablesen und das Gerät von Hand eintragen.
- **Sitzungen am Gateway:** Das Add-on hält zwei Sitzungen. Ein **MH201 nimmt
  höchstens vier** an – läuft daneben noch ein anderes Programm mit zwei
  Sitzungen, ist er voll, und MyHOME_Suite kommt nicht mehr hinein. Die fünfte
  Verbindung wird angenommen und sofort geschlossen; im Protokoll steht dann
  `an MH201 allows only four sessions at a time`. Ein F461 nahm mindestens acht.
- **Gateway freigeben:** Die IP-Adresse von Home Assistant muss im Gateway im
  erlaubten IP-Bereich liegen, sonst lehnt es die Anmeldung ab
  (`gateway refused the session`).

### 1.3 Lokal installieren (für Entwickler)

Wer einen eigenen Stand ausprobieren will, legt den Ordner `myhome_scs_mqtt` aus
dem Repository als `/addons/myhome_scs_bridge` auf das Gerät (Add-on **Samba
share** oder ein SSH-Add-on). Aus einem Klon heraus, ohne die Dateien, die
Betriebssystem und Python hinterlassen:

```bash
git archive --format=tar.gz --prefix=myhome_scs_bridge/ \
  -o myhome_scs_bridge.tar.gz HEAD:myhome_scs_mqtt
```

Das Archiv nach `/share` kopieren und im Terminal (Add-on *Terminal & SSH*)
entpacken:

```bash
cd /addons && tar -xzf /share/myhome_scs_bridge.tar.gz
```

Danach im Store Menü ⋮ → **Nach Updates suchen**; unter **Lokale Add-ons**
erscheint **MyHome SCS Bridge**. Installieren, konfigurieren und starten wie in
1.1 ab Schritt 4.

- Lokal heißt das Add-on `local_myhome_scs_bridge` und hat **eigene Daten**
  (`/addon_configs/local_myhome_scs_bridge/`). Für Home Assistant ist es ein
  anderes Add-on als das aus dem Repository.
- **Nicht beide zugleich laufen lassen:** Mit derselben `instance_id` melden
  beide dieselben Entities, und am Gateway belegen sie vier Sitzungen.
- Ein Update zeigt Home Assistant nur bei höherer Version in `config.yaml` an;
  bei gleicher Version deinstallieren und neu installieren – **vorher** die
  Gerätedatei sichern.

## 2. Optionen

Im Tab **Konfiguration** stehen die Optionen, die fast jede Anlage braucht:

| Option | Standard | Bedeutung |
|---|---|---|
| `gateway_host` | leer (Pflicht) | IP-Adresse des Gateways |
| `gateway_port` | `20000` | OpenWebNet-Port |
| `gateway_password` | `12345` | OPEN-Passwort; das klassische Verfahren (MH201) verlangt reine Ziffern, HMAC (F461) erlaubt auch Buchstaben |
| `auto_discover` | `true` | unbekannte Bus-Adressen automatisch anlegen |
| `scan_on_start` | `true` | Bus beim Start scannen, solange kein Gerät bekannt ist |
| `poll_interval` | `300` | Sekunden zwischen zwei Abfragerunden, `0` = aus |
| `log_level` | `info` | `trace`, `debug`, `info`, `warning`, `error` |

Alles Weitere hat einen sinnvollen Standard und ist ausgeblendet. Der Schalter für
ungenutzte optionale Optionen im selben Tab (englisch *Show unused optional
configuration options*) blendet es ein. Eine Option, die schon einmal gespeichert
wurde, bleibt sichtbar und behält ihren Wert.

| Option | Standard | Bedeutung |
|---|---|---|
| `gateway_auth` | `auto` | `auto`, `none`, `open` (klassische Nonce) oder `hmac` – nur zur Fehlersuche erzwingen |
| `mqtt_host` … `mqtt_password` | leer | eigener Broker oder Benutzer; leer = Broker aus Home Assistant |
| `mqtt_discovery_prefix` | `homeassistant` | muss zum Präfix der MQTT-Integration passen |
| `mqtt_base_topic` | `scs_bridge` | Präfix aller Status- und Kommando-Topics |
| `devices_file` | `/config/devices.yaml` | Pfad im Add-on; auf dem Host `/addon_configs/474ea02f_myhome_scs_bridge/devices.yaml` (lokal installiert: `local_myhome_scs_bridge`) |
| `instance_id` | `scs_bridge` | Kennung dieser Instanz: Präfix jeder `unique_id`, Discovery-Knoten, Teil der MQTT-Client-ID. Nur Kleinbuchstaben, Ziffern und `_`, höchstens 32 Zeichen, nicht `myhome_scs_bridge` enthalten. **Nur ändern, wenn das Add-on mehrfach läuft** (Kapitel 6) – eine Änderung legt alle Entities neu an |
| `name_prefix` | leer | steht vor jedem Gerätenamen, z. B. `Haus 2` → „Haus 2 Küche". Leer = Namen unverändert |
| `scan_zones` / `scan_meters` / `scan_contacts` | `20` / `8` / `20` | Umfang des Scans |
| `bus_brake_threshold` | `3` | so viele Störungen (abgelehnt oder unbeantwortet) … |
| `bus_brake_window` | `3.0` | … innerhalb so vieler Sekunden lassen die Bremse greifen (Kapitel 4) |
| `command_reserve` | `1.5` | Frames pro Sekunde, die für Befehle frei bleiben; Abfragen und Scan dürfen nur den Rest der fünf Frames nutzen |
| `dead_after` | `3` | so oft hintereinander abgelehnt = Adresse stillgelegt (nicht mehr abgefragt, in HA „nicht verfügbar“); `0` schaltet das ab |

## 3. Weboberfläche

In der Seitenleiste unter **MyHome SCS Bridge**, über Ingress – kein
zusätzlicher Port, keine zweite Anmeldung. Die Oberfläche nimmt nur
Verbindungen über Home Assistants Ingress an.

- **Kacheln oben** zeigen den Zustand auf einen Blick: Gateway, MQTT, Geräte
  (mit den stillgelegten Adressen), Bus, Warteschlange, Bremse und Bus-Scan. Der
  Rand links ist grün, wenn etwas in Ordnung ist, gelb bei einer Auffälligkeit
  und rot bei einer getrennten Verbindung. Unten rechts steht die Version.
- **Geräte bearbeiten, anlegen und löschen** – beim Speichern landen
  eingetragene und automatisch erkannte Geräte gemeinsam in der Gerätedatei. Ein
  Gerät mit dem Kennzeichen **neu** wurde am Bus gefunden und steht noch nicht in
  der Gerätedatei. Das **Suchfeld** neben den Knöpfen zeigt nur die Zeilen, deren
  Name oder Adresse passt.
- **Zustand je Gerät** – neben dem Namen steht, was das Gerät gerade tut
  (`an · 40 %`, `öffnet`, `21.5 °C · Soll 20.0 °C`, `850 W`, `stillgelegt`). Ein
  Strich heißt: Es ist kein Zustand bekannt. Taster und Szenario-Module haben
  keinen, dort steht er immer. Ein Rollladenaktor, der seine Position nicht
  meldet, behält den Strich bis zur ersten Fahrt: Im Stand sagt er nur, dass er
  steht, nicht ob offen oder zu. Bei Lichtern und Schaltaktoren schaltet
  **Schalten** das Gerät um – so zeigt sich, welche Lampe an einer Adresse hängt.
  Rollläden und Heizzonen haben den Knopf bewusst nicht. Der Befehl geht denselben
  Weg wie einer aus Home Assistant.
- **Entfernte Adressen bleiben weg** – eine gelöschte Zeile käme sonst wieder,
  sobald sich die Adresse am Bus meldet (`auto_discover`). Mit dem Speichern merkt
  sich das Add-on die entfernten Adressen und legt sie nicht mehr an, auch nicht
  bei einem Bus-Scan. Sie stehen unten unter **Ausgeblendete Adressen**;
  **zurückholen** (vor dem Speichern) bringt die Zeile wieder, **wieder zulassen**
  (danach) nimmt die Adresse von der Liste. Die Liste liegt in den Daten des
  Add-ons (`ignored.json`), nicht in der Gerätedatei.
- **Die Liste wird geprüft, während sie bearbeitet wird** – mit denselben
  Geräteklassen, die die Gerätedatei beim nächsten Start lesen. Fehler stehen rot
  am Feld und über der Tabelle: eine Adresse doppelt (auch als Licht und als
  Schaltaktor), eine Zeile mit Namen ohne Adresse, Zeichen, die in keiner Adresse
  vorkommen, Schließer und Öffner zugleich, Warm über Kalt, negative Zeiten.
  Solange ein Fehler in der Liste steht, wird nicht gespeichert. Leere Zeilen
  werden wie bisher nicht mitgespeichert.
- **Speichern & neu starten** übernimmt Änderungen sofort, **Nur speichern**
  beim nächsten Start. Bis dahin steht über der Liste ein Hinweis mit dem Knopf
  **Jetzt neu starten**, und die Seite zeigt weiter den gespeicherten Stand.
  „Ungespeicherte Änderungen“ neben den Knöpfen erinnert daran, dass noch nichts
  geschrieben ist.
- **Hinweise über der Geräteliste**, wenn etwas eine Entscheidung braucht
  (Kapitel 3.2).
- **Bus scannen / Gründlich scannen** – die Kachel **Bus-Scan** zeigt den
  Fortschritt, die Knöpfe sind solange gesperrt, und neu gefundene Geräte
  erscheinen von selbst in der Liste.
- **Bus-Mitschnitt** mit Uhrzeit (bei Wiederholungen die letzte), Zahl der
  Wiederholungen und der Geräteart samt Adresse; darüber ein Feld, um einen Frame
  von Hand zu senden. Angenommen wird genau ein Frame aus Ziffern, `*` und `#`;
  die Antwort des Gateways (angenommen, abgelehnt, keine Antwort) erscheint als
  Meldung. Eine Ablehnung von Hand zählt nicht für die Bremse. **Filtern** zeigt
  nur Zeilen mit einer Adresse, einem Frame oder einer Geräteart, **Anhalten**
  lässt die Liste stehen, **Leeren** räumt sie ab. Die Liste steht auch still,
  solange darin gescrollt oder Text markiert ist. Steht eine Adresse noch nicht in
  der Geräteliste (bei abgeschalteter Geräteerkennung oder nach dem Löschen einer
  Zeile), holt **+ übernehmen** sie dorthin.
- **Auf dem Handy** wird aus jeder Tabellenzeile eine kleine Karte mit
  beschrifteten Feldern. **Hell oder dunkel** richtet sich nach dem Thema von Home
  Assistant; außerhalb von Home Assistant nach dem Betriebssystem.

### 3.1 Farbige Leuchten (RGBW) und Tunable White

Gilt für DALI-Leuchten hinter dem DALI-Gateway, die Farbe oder Weißtemperatur
können. Gemessen an der Anlage am 19.09.2026.

In der Zeile der Leuchte gibt es fünf Felder:

| Feld | Bedeutung |
|---|---|
| **Dimmer** | Helligkeit in Prozentschritten (Dimension 1) |
| **RGBW** | Farbe über Dimension 12 – Home Assistant zeigt das Farbrad |
| **TunableW** | Weißtemperatur über Dimension 14 – Home Assistant zeigt den Weißregler |
| **Warm (K)** | wärmster Wert der Leuchte, Standard 2000 |
| **Kalt (K)** | kältester Wert der Leuchte, Standard 6200 |

- **Helligkeit und Farbe sind getrennt.** Die Farbe trägt nur Farbton und
  Sättigung; wie hell die Leuchte brennt, steht weiter im Dimmwert. Deshalb
  ändert ein Farbwechsel die Helligkeit nicht und umgekehrt. (Der dritte Wert
  im Farb-Frame ist immer 100 – er ist **nicht** die Helligkeit.)
- **RGBW und TunableW dürfen beide gesetzt sein.** Home Assistant zeigt immer
  die zuletzt gemeldete Art an: meldet die Leuchte eine Farbe, steht sie auf
  Farbe, meldet sie eine Weißtemperatur, steht sie auf Weiß.
- **Beide Häkchen setzen den Dimmer mit** – eine DALI-Leuchte mit Farbe dimmt
  immer in Prozentschritten.
- **Selbst erkannt:** Sobald die Leuchte einmal eine Farbe oder eine
  Weißtemperatur meldet (etwa weil jemand sie am Taster oder in MyHOME_Suite
  verstellt), setzt das Add-on das Häkchen selbst, meldet die Leuchte in Home
  Assistant neu an und schreibt es beim nächsten Speichern in die Gerätedatei.
- **Warm/Kalt begrenzen nur die eigenen Befehle.** Die Leuchte schneidet ohnehin
  auf ihren Bereich zu; die Felder verhindern Frames, die nichts bewirken, und
  sagen Home Assistant, welchen Bereich es anbieten soll. Meldet die Leuchte
  einen Wert außerhalb, wird er auf den Bereich gezogen.
- **Einschalten samt Farbe:** Eine ausgeschaltete Leuchte ignoriert einen
  Farbbefehl und geht davon *nicht* an. Das Add-on schickt deshalb zuerst den
  Einschaltbefehl (oder die Helligkeit) und danach die Farbe – zwei Frames direkt
  nacheinander, der zweite, sobald das Gateway den ersten quittiert hat.
- **Nach einem Neustart** fragt das Add-on Farbe und Weißtemperatur einmal ab,
  bis die Leuchte geantwortet hat. Danach kommt jede Änderung von selbst über
  den Bus; im Ruhebetrieb entsteht keine zusätzliche Last.

Die Frames dazu, falls du im Bus-Mitschnitt mitliest:

```
*#1*0211*#12*120*100*100##   Farbe setzen: Farbton 120°, Sättigung 100 %
*#1*0211*12*120*100*100##    Antwort der Leuchte
*#1*29*#14*37037##           Weißtemperatur setzen: 2700 K
*#1*29*14*37037##            Antwort der Leuchte
*#1*0211*12##                Farbe abfragen      (Sonde)
*#1*29*14##                  Weißtemperatur abfragen (Sonde)
```

Der Wert hinter `#14` ist **Mired × 100**, also `100 000 000 / Kelvin`:
2000 K = 50000, 2700 K = 37037, 4000 K = 25000, 6200 K = 16129. Je größer der
Wert, desto wärmer das Licht. (Beim Messen wurde 2700 K von Hand als 37040
getippt – über 370,4 Mired gerundet. Beides ist dieselbe Einstellung, 0,2 K
auseinander.)

Home Assistant bekommt die Weißtemperatur in **Kelvin** (Discovery-Felder
`color_temp_kelvin`, `min_kelvin`, `max_kelvin` der MQTT-Light-Integration,
siehe <https://www.home-assistant.io/integrations/light.mqtt/>). Diese Felder
gibt es seit Anfang 2025; eine ältere Home-Assistant-Version würde stattdessen
Mired erwarten.

### 3.2 Was das Add-on aus Home Assistant entfernt – und wann nicht

Home Assistant behält eine Entity, solange ihre Anmeldung im Broker steht. Wird
ein Gerät aus der Geräteliste gelöscht, muss das Add-on deshalb auch die Anmeldung
löschen – das tut es bei jedem Start für alles, was es nicht mehr kennt. Home
Assistant vergisst die Entity dann samt Namen, Raum und Verlauf. Damit das nur
Geräte trifft, die wirklich weg sollen, gelten seit 1.24.0 vier Regeln:

1. **Unvollständige Liste = nichts wird entfernt.** Lässt sich die Gerätedatei
   nicht lesen, ist ein Abschnitt falsch geschrieben (`ligths:`) oder passt ein
   Wert nicht (`travel_time: 25s`), steht über der Geräteliste rot, was nicht
   gelesen wurde. Beheben und neu starten.
2. **Mehr als fünf Geräte auf einmal = nur nach Bestätigung.** Über der
   Geräteliste steht dann, welche Geräte es wären. Erst prüfen: Zeigt
   `devices_file` auf die richtige Datei? Wurde das Add-on ohne seine Daten neu
   installiert oder umgezogen? Wurde `auto_discover` abgeschaltet, bevor die
   erkannten Geräte gespeichert waren? Sollen die Geräte wirklich weg, räumt der
   Knopf **Aus Home Assistant entfernen** auf (zwei Klicks). Solange die
   Bestätigung aussteht, bleibt alles stehen und es startet kein automatischer
   Bus-Scan. Im Protokoll: `… devices … are no longer in the device file or the
   discovery memory`.
3. **Die Seite speichert keinen veralteten Stand.** Findet das Add-on ein Gerät,
   während die Seite offen ist, lädt sie es nach. Ein Speichern von einem älteren
   Stand wird abgelehnt; die Seite ergänzt die neuen Geräte und meldet „Nichts
   gespeichert – bitte prüfen und noch einmal speichern“. Ebenso übernimmt sie,
   was in einem zweiten Fenster gespeichert wurde. Zeilen, an denen hier noch
   etwas offen ist, bleiben dabei, wie sie sind.
4. **Die ersetzte Gerätedatei bleibt liegen.** Neben der Gerätedatei stehen nach
   dem Speichern `devices.yaml.bak` (der Stand davor) und
   `devices.yaml.manual.bak` (der letzte von Hand geschriebene Stand, mit allen
   Kommentaren). Zurückholen: Add-on stoppen, die Sicherung über die Gerätedatei
   kopieren, starten.

**Luftfeuchtigkeit und Lüfter** einer Heizzone meldet das Add-on erst an, wenn die
Zone sie geliefert hat. Nach einem Neustart bleiben beide bis dahin mit dem
letzten Wert stehen. Wird ein Thermostat gegen einen ohne Feuchtefühler oder ohne
Lüfter getauscht, bleibt der alte Sensor deshalb stehen: In Home Assistant unter
MQTT das Gerät der Zone löschen und das Add-on neu starten – es kommt nur wieder,
was es noch gibt. Ist in der Geräteliste bei dieser Zone **Lüfter** angehakt, dort
auch das Häkchen entfernen und speichern.

## 4. Buslast und Bremse

Wie schnell das Add-on sendet, entscheidet eine einzige Stelle – für Befehle,
Abfragen, Keepalive und den Bus-Scan gleichermaßen:

- **Harte Obergrenze:** höchstens fünf Frames pro Sekunde, kurze Spitzen bis
  zehn, damit ein einzelner Befehl nie wartet.
- **Reserve für Befehle:** Der eigene Hintergrundverkehr (Abfragerunde, Sonden,
  Bus-Scan) darf nur `5 − command_reserve` Frames pro Sekunde ziehen. So bleibt
  auch während eines Scans Platz für einen Tastendruck.
- **Bremse:** Liegen `bus_brake_threshold` Störungen innerhalb von
  `bus_brake_window` Sekunden, wächst der Mindestabstand zwischen zwei Frames je
  weiterer Störung um 0,5 s, höchstens auf 2 s. Jede Quittung verkleinert ihn
  um 0,1 s, und nach jedem störungsfreien Zeitfenster **halbiert** er sich –
  aus 2 s werden so in wenigen Sekunden 0 statt in Minuten.
- **Ablehnungen zählen nur, wenn sie von mehreren Adressen kommen.** Eine
  einzige nicht vorhandene Adresse, die bei jeder Runde abgelehnt wird, bremst
  damit nichts mehr (sie wird zusätzlich stillgelegt, siehe unten).
  **Ausbleibende Antworten** zählen dagegen immer – das ist das ehrlichste
  Zeichen für einen überlasteten Bus.
- **Die Bremse gilt nur für den Hintergrund.** Ein Befehl aus Home Assistant
  wartet nie auf sie; sie schützt den Bus vor der eigenen Last des Add-ons, und
  das ist kein Grund, einen Tastendruck zu verzögern. Jede Spur der
  Warteschlange hat dafür einen eigenen Sender.
- **Abgelehnte Fähigkeits-Abfragen zählen nie** („hat diese Zone einen
  Lüfter?“ – eine Ablehnung ist dort eine Antwort). Stille zählt immer.
- Es gilt jeweils die strengere Regel; die Wartezeiten addieren sich nicht.
  Nach einem Wiederverbinden beginnt die Verbindung ohne Bremse; die Zähler
  laufen weiter.
- Die Antworten des Bus-Scans kennt das Add-on nicht einzeln – der Scan wartet
  auf dieselbe Grenze und Bremse, bewegt die Bremse aber nicht selbst.
- Unabhängig davon lassen Rollläden den Kontrollblick während einer Fahrt aus,
  solange mehr als vier Frames in der Warteschlange stehen. Dieselbe Frage steht
  nie zweimal darin.
- **Befehle überholen wartende Fragen.** Halten viele Rollläden zugleich an,
  fragt das Add-on ebenso oft nach der Position. Ein Lichtschalter, der in diesem
  Augenblick gedrückt wird, kommt trotzdem als Nächstes dran.
- **Öffnen und Schließen werden nicht im Sekundentakt verfolgt.** Während der
  Fahrt steht in Home Assistant „öffnet“ bzw. „schließt“, die Position bleibt bis
  zum Halt die alte – aus den Endlagen heraus 99 % bzw. 1 %, denn bei 100 % und 0
  % sperrt Home Assistant den Pfeil, mit dem man umkehren will. Bleibt der Motor
  stehen, holt das Add-on die Position mit **einer** Abfrage. Lehnt das Gateway
  sie ab, fragt es noch viermal, mit Pausen von 3, 6, 12 und 24 Sekunden; so
  lange, zusammen knapp eine Minute, bleibt „öffnet“ bzw. „schließt“ stehen. Kommt
  die Stopp-Meldung nicht an, sieht es alle 30 Sekunden einmal nach; einen Aktor,
  der seine Position nicht meldet, hält es nach drei Minuten für angekommen. Nur
  eine Zwischenstellung, die das Add-on selbst anfahren muss (Regelkreis), fragt
  weiter jede Sekunde – ohne das träfe sie das Ziel nicht. Ab etwa fünf solchen
  Fahrten zugleich reichen fünf Frames pro Sekunde dafür nicht mehr ganz: Der Halt
  liegt dann 5 bis 15 Prozent daneben, bei schnellen Motoren (volle Fahrt in
  höchstens 15 Sekunden) auch 20 und mehr. Hält jemand den Rollladen unterwegs an
  oder schickt ihn zurück, hört es nach wenigen Sekunden auf. Einen Aktor mit
  eingetragener Fahrzeit (`travel_time`) fährt das Add-on nach der Uhr, ganz ohne
  zu fragen.
- **Lamellen warten, bis der Raffstore steht.** Für sie gibt es am Bus keinen
  eigenen Befehl, nur einen kurzen Motorimpuls, und der würde eine laufende Fahrt
  beenden. Eine Szene mit Höhe und Lamellen stellt deshalb zuerst die Höhe ein.
  Die Lamellen folgen gut zwei Sekunden nach dem Halt: Auch ein Aktor, der nur die
  Richtung wechselt, hält dazwischen kurz an.
- **Der Stopp eines Lamellen-Impulses überholt alles, was wartet.** Von seiner
  Dauer hängt der Winkel ab; sie zählt von dem Augenblick an, in dem der Impuls
  hinausgeht. Lehnt das Gateway den Impuls oder den Stopp ab, wiederholt ihn das
  Add-on bis zu fünfmal, innerhalb von gut sechs Sekunden, den Stopp danach noch
  bis zu dreimal: Ohne ihn liefe der Raffstore bis in die Endlage. Als Einziger
  wartet dieser Stopp nicht auf die Obergrenze: Er ist dort schon mit dem Impuls
  abgerechnet.

### 4.1 Takt der Abfragerunde

Eine Abfragerunde verteilt sich über die **Hälfte** von `poll_interval`, damit
die andere Hälfte ruhig bleibt – statt wie früher mit festen 0,5 s je Frame
einen Schwall zu erzeugen. Grenzen: nie schneller als 0,5 s (das erlaubt die
Buslast nicht) und nie langsamer als 5 s je Frame.

Wie viele Abfragen eine Runde hat, hängt am Gerätetyp (aus dem Code gezählt):

| Gerät | Frames je Runde |
|---|---|
| Licht | 1 (in der ersten Runde 2) |
| Dimmer | 2 (farbige Leuchten bis zur ersten Antwort 3 bis 4) |
| Rollladen mit Positionsmeldung | 1 |
| Rollladen ohne Positionsmeldung | 2 |
| Heizzone | 6 (Status, Temperatur, Sollwert, Ventile, zwei Sonden) |
| Melder | 2 (Lux, Präsenz) |
| Energiezähler | 2 bis 4 |
| Kontakt | 1 (0, solange weder Schließer noch Öffner angehakt ist) |
| Taster, Szenario-Modul | 0 |

Zwei Beispiele: **40 Geräte** (18 Lichter ohne Dimmer, 9 Rollläden ohne
Positionsmeldung, 5 Zonen, 1 Melder, 7 Taster) ergeben **68 Abfragen** – bei
`poll_interval: 300` also ein Frame alle 2,2 s, rund 27 Frames pro Minute. **200
Geräte** ergeben **365 Abfragen**; bei 300 s wäre der Takt rechnerisch 0,41 s und
damit schneller als erlaubt – dann greift die Untergrenze von 0,5 s, die Runde
dauert 3 Minuten und im Protokoll steht ein Hinweis. Für so eine Anlage besser
`poll_interval: 900`: Takt 1,2 s, Runde 7,5 Minuten, etwa 25 Frames pro Minute im
Mittel.

### 4.2 Stillgelegte Adressen

Wird eine Adresse `dead_after`-mal hintereinander abgelehnt, fragt das Add-on
sie nicht mehr ab:

- Im Protokoll steht einmal `Adresse 12342 (…) wurde 3-mal abgelehnt – sie wird
  vorerst nicht mehr abgefragt` (Stufe warning).
- In Home Assistant wird das Gerät **nicht verfügbar** (eigenes Topic
  `<basis>/<typ>/<adresse>/reachable`, retained).
- In der Weboberfläche steht in der Kachel **Geräte**
  `1 stillgelegt: lights 12342`.
- Alle zehn Minuten geht **eine** Abfrage raus. Antwortet die Adresse – oder
  meldet sie sich von selbst über den Bus –, ist sie sofort wieder normal
  (`… antwortet wieder`, Stufe info).
- **Befehle aus Home Assistant gehen immer raus.** Nur das regelmäßige Abfragen
  ruht; so lässt sich ein korrigierter Eintrag sofort ausprobieren.
- **Fragen an einen Rollladen während und nach einer Fahrt zählen nicht mit.**
  Halten zwanzig zugleich an und das Gateway ist gerade überlastet, lehnt es
  reihenweise ab – das sagt nichts über die einzelne Adresse. Ebenso wenig zählen
  die Wiederholungen eines Lamellen-Impulses.

Das ist der Normalfall für einen Tippfehler in der Gerätedatei oder ein
ausgebautes Gerät. Zeigt die Kachel ein Gerät, das es wirklich gibt, dann
stimmt die Adresse nicht – oder das Gateway erreicht es nicht.

Zwei Adressen werden **nie** stillgelegt: eine, die sich zwei Geräte absichtlich
teilen (ein BMSE-Melder neben einem Lichtpunkt – aus der Adresse allein ist
nicht zu erkennen, wen eine Abfrage meinte), und eine, deren Abfragen nur in
*derselben* Runde abgelehnt wurden (eine Heizzone fragt sechs Dinge auf einmal;
ein kurzer Lastschwall ist kein Beweis, dass sie fehlt).

### 4.3 Während eines Bus-Scans

Der Scan bleibt absichtlich schnell. Seine Abfragen gelten als
Hintergrundverkehr: Sie lassen die Reserve für Befehle frei, und ihre Ablehnung
(die meisten gescannten Adressen gibt es nicht) kann die Bremse nie auslösen.
**Schalten ist währenddessen träge, funktioniert aber.** Die Kachel **Bus-Scan**
zeigt den Fortschritt und den Hinweis „Schalten kann dauern“.

Nach dem Scan wird die Hintergrund-Warteschlange geleert – was dort steht, ist
Minuten alt, und der Scan hat gerade alles abgefragt. Die Abfragerunde startet
30 Sekunden später einmal neu. Im Protokoll: `N queued requests dropped - they
are out of date`.

### 4.4 Wo die Zahlen stehen

- **Weboberfläche** (Seitenleiste *MyHome SCS Bridge*), Kacheln oben: **Bus**
  (`…/min` gesendet und empfangen), **Warteschlange**, **Bremse** (`aus` oder der
  Abstand in Sekunden, darunter abgelehnte Frames und Frames ohne Antwort) und
  **Geräte** (darunter die stillgelegten Adressen). Sie aktualisieren sich alle
  drei Sekunden.
- **`/api/status`** liefert dieselben Werte als JSON: `sent`, `received`,
  `sent_per_minute`, `received_per_minute`, `queue`, `throttled` (wie oft die
  harte Grenze von 5 Frames/s gebremst hat), `refused`, `unanswered`,
  `brake_gap` (aktueller Mindestabstand in Sekunden, `0` = keine Bremse),
  `dropped`, `silenced` (Liste der stillgelegten Adressen), `scanning` und
  `instance` (bei mehreren Instanzen das Namenspräfix bzw. die `instance_id`,
  bei einer einzigen Instanz leer – siehe Kapitel 6).
- **Home Assistant**, Gerät *MyHome SCS Bridge*: Diagnose-Sensoren
  **Abgelehnte Frames** und **Unbeantwortete Frames** (Zähler seit dem Start,
  höchstens alle 5 Sekunden aktualisiert).

Mit `log_level: debug` steht zu jedem Frame die Wartezeit im Protokoll, mit
`trace` zusätzlich jeder gesendete und empfangene Frame auf die Millisekunde. Das
Protokoll wird damit schnell lang – danach wieder auf `info` stellen.

| Zeile | Stufe | Bedeutung |
|---|---|---|
| `[command] >>> *1*1*12##` / `[event] <<< *1*1*12##` | trace | ein Frame raus bzw. rein |
| `sent *1*1*12## after 0.00s in the queue, 0.06s until: acknowledged` | debug | Latenz eines Frames: Wartezeit in der Warteschlange, dann bis zur Antwort (enthält Obergrenze und Bremse) |
| `gateway is busy (3 troubles within 3.0s, last: refused) - slowing down` | info | Bremse greift (höchstens alle 10 Minuten als info) |
| `brake - 1.0s between two frames after: no answer` | debug | Bremse zieht weiter an |
| `holding back 0.42s (background)` | debug | eine Abfrage wartet – wegen Bremse, Reserve oder harter Grenze |
| `holding back 0.20s (command)` | debug | ein Befehl wartet; das kann **nur** die harte Grenze von 5 Frames/s sein |
| `the gateway keeps up again - brake released` | debug | Bremse wieder gelöst |
| `[command] gateway refused *#1*99##` | warning | Ablehnung (je Frame nur beim ersten Mal als Warnung) |
| `[command] no answer for *#1*99##` | warning | keine Antwort (je Frame nur beim ersten Mal als Warnung) |

## 5. Bus-Scan

Der Scan fragt den Bus aktiv ab und sendet ausschließlich Status- und
Dimensionsabfragen – er schaltet nichts. Auslösen: automatisch beim ersten
Start ohne bekannte Geräte, über die Knöpfe **Bus scannen** / **Bus gründlich
scannen** am Gerät *MyHome SCS Bridge* oder in der Weboberfläche. Neben der
Gerätedatei entsteht `scan_result.yaml` als fertige Vorlage. Taster findet ein
Scan nicht – sie melden sich erst beim Drücken; Szenario-Module müssen von Hand
eingetragen werden (Kapitel 1.2).

## 6. Zweite Anlage: Second Instance

Ein Home Assistant kann mehrere MyHome-Anlagen anbinden – mit einer App je Anlage,
also je Gateway. Aus einem Repository installiert Home Assistant eine App aber nur
einmal. Für die zweite Anlage steht deshalb im selben Repository noch eine App bereit:
**MyHome SCS Bridge Second Instance**. Sie ist dasselbe Programm mit eigenem Namen,
eigenen Kennungen und eigenen Updates.

**Lief die zweite Anlage bisher über eine lokale Kopie?** Dann vor dem ersten Start das
Kapitel 3 in der
[Dokumentation der Second Instance](https://github.com/Electix05/myhome-scs-bridge/blob/main/myhome_scs_second_instance/DOCS.md)
lesen. Damit bleiben Geräte, Namen und Verlauf erhalten.

### 6.1 Einrichten

1. Im App-Store unter **MyHome SCS Bridge** die App **MyHome SCS Bridge Second
   Instance** installieren. Fehlt sie: Menü ⋮ → **Nach Updates suchen**.
2. Im Tab **Konfiguration** `gateway_host` und `gateway_password` der **zweiten**
   Anlage eintragen. Empfehlenswert ist auch `name_prefix`, z. B. `Haus 2`: Dann heißen
   die Geräte in Home Assistant „Haus 2 Küche“ statt „Küche“, und die Diagnose-Geräte
   der beiden Apps sind zu unterscheiden.
3. Speichern und starten.

An der ersten App ändert sich dabei nichts.

### 6.2 Was die beiden Apps auseinanderhält

Drei Optionen müssen sich **zwingend** unterscheiden. In der Second Instance sind sie
schon passend eingestellt:

| Option | erste App | Second Instance |
|---|---|---|
| `instance_id` | `scs_bridge` | `scs_second_instance` |
| `mqtt_base_topic` | `scs_bridge` | `scs_second_instance` |
| `devices_file` | `/config/devices.yaml` | `/config/devices_second_instance.yaml` |

**Warum es ohne eigene Kennungen nicht geht:** Zwei Instanzen würden für dieselbe
Bus-Adresse **dieselbe `unique_id`** erzeugen (ein Licht „12“ in Haus 1 und in Haus 2
wären für Home Assistant ein Gerät) und beim Aufräumen die Discovery-Nachrichten der
anderen löschen.

Ist nur ein Teil der drei Optionen umgestellt, steht beim Start eine Warnung im
Protokoll (`This looks like a half-converted second instance …`). Wer nur **eine**
Instanz betreibt, kann sie ignorieren.

### 6.3 Was dabei zu bedenken ist

- **Sitzungen am Gateway:** Jede Instanz hält **zwei** Sitzungen zu **ihrem**
  Gateway. Zwei Instanzen an zwei Gateways sind also je zwei – unkritisch. Ein
  **MH201 nimmt höchstens vier** Sitzungen an; zwei Instanzen auf dasselbe
  Gateway zu richten füllt es vollständig (siehe Kapitel 1.2).
- **Ein Broker genügt.** Beide Instanzen melden sich am selben MQTT-Broker an,
  mit eigener Client-ID (`instance_id` + Rechnername).
- **Die `instance_id` nachträglich zu ändern kostet die Historie.** Sie steckt
  in jeder `unique_id`; nach einer Änderung legt Home Assistant alle Entities
  neu an, die alten bleiben als „nicht verfügbar“ zurück. Für die erste,
  bestehende Instanz deshalb `scs_bridge` **so lassen**.
- **Beide Instanzen räumen nur im eigenen Zweig auf:** `<mqtt_base_topic>/…` und
  `homeassistant/+/<instance_id>/+/config`.

### 6.4 Dritte Anlage: lokale Kopie

Für jede weitere Anlage braucht es eine **lokale Kopie** des Add-on-Ordners mit eigenem
Slug. Von GitHub bekommt sie keine Updates.

Den Ordner `myhome_scs_mqtt` wie in Kapitel 1.3 beschrieben auf das Gerät bringen, aber
unter einem eigenen Namen, z. B. `/addons/myhome_scs_bridge_3` (im Befehl dort
`--prefix=myhome_scs_bridge_3/`). In der `config.yaml`
darin drei Zeilen ändern – am Slug erkennt der Supervisor, dass es ein anderes Add-on
ist:

```yaml
name: MyHome SCS Bridge Haus 3
slug: myhome_scs_bridge_3
panel_title: MyHome SCS Bridge Haus 3
```

Danach im Store Menü ⋮ → **Nach Updates suchen**. Unter **Lokale Add-ons** steht nun
*MyHome SCS Bridge Haus 3*. **Vor dem ersten Start** die drei Optionen aus Kapitel 6.2
auf eigene Werte setzen, z. B. `scs_haus3`, `scs_haus3` und `/config/devices_haus3.yaml`.
Sie sind ausgeblendet; der Schalter für ungenutzte optionale Optionen blendet sie ein
(Kapitel 2).

Bei jedem Update den Ordner neu anlegen und die drei Zeilen wieder anpassen.

## 7. Diagnose-Werkzeug ohne Home Assistant

Im Add-on-Ordner steckt ein Kommandozeilen-Werkzeug, das nur Python ab 3.11
braucht – weder MQTT noch PyYAML. Aus einem Klon des Repositorys:

```bash
cd myhome_scs_mqtt
export OWN_PASSWORD=12345
python3 -m app.probe --host 192.0.2.10              # Anmeldung, Firmware
python3 -m app.probe --host 192.0.2.10 --scan       # Anlage abfragen, scan_result.yaml
python3 -m app.probe --host 192.0.2.10 --monitor 60 # 60 s Bus mitschneiden
```

`--scan` schreibt die Vorlage in den aktuellen Ordner; mit `--report <Pfad>`
landet sie woanders.

Das Passwort kommt nur aus `OWN_PASSWORD`, nie aus einem Argument. Das Werkzeug
öffnet wie das Add-on beide Sitzungen (ein MH201 antwortet nur auf der
Ereignis-Sitzung) – bei laufendem Add-on sind am MH201 damit alle vier Plätze
belegt. `--verbose` zeigt jeden Frame.

## 8. MQTT-Topics

Alles hängt unter `mqtt_base_topic` (Standard `scs_bridge`), nach Gerätetyp
sortiert: `scs_bridge/light/12/state`, `scs_bridge/cover/21/position`,
`scs_bridge/climate/1/temperature`, `scs_bridge/keypad/22/button/1` usw.
Kontakte heißen nach ihrer Nummer (`contact/1`), mit abweichendem `bus_prefix`
zusätzlich nach dem Präfix (`contact/4_1` für IR-Schnittstelle 1);
Heizungsaktoren an einer Zone tragen die Zone (`pump/8_1`), die Pumpe an der
Zentrale nur ihre Nummer (`pump/3`).
Befehle nur auf den `…/set`-Topics. Unter `scs_bridge/bridge/` liegen `lwt`
(läuft das Add-on?), `availability` (steht die Gateway-Verbindung?), `link`,
`scan`, `devices` (Verzeichnis aller Geräte), `refused` und `unanswered`.
Tastendrücke sind nie retained und haben eine konstante Nutzlast; Zustände sind
retained, außer der Bewegung eines Melders.

## 9. Fehlersuche

| Symptom im Protokoll | Ursache und Abhilfe |
|---|---|
| `No gateway host configured` | `gateway_host` in der Konfiguration eintragen |
| `gateway refused the session` | IP von Home Assistant liegt nicht im freigegebenen IP-Bereich des Gateways |
| `gateway rejected the OPEN password` / `(HMAC)` | falsches OPEN-Passwort |
| `gateway closed the connection during login - an MH201 allows only four sessions` | Sitzungen belegt: MyHOME_Suite, eine zweite Instanz oder das Diagnose-Werkzeug schließen |
| `keepalive timed out - dropping the command session` | Gateway antwortet nicht; die Verbindung wird neu aufgebaut |
| `gateway is busy … slowing down` | Bremse greift – siehe Kapitel 4 |
| `No MQTT broker found` | Mosquitto-Add-on installieren oder `mqtt_*` von Hand setzen |
| `web interface: refused a request from …` | ein Zugriff kam nicht über Home Assistants Ingress |
| `Not every device could be read - nothing is removed from the broker` | ein Eintrag der Gerätedatei ließ sich nicht lesen; was genau, steht in den Zeilen davor und rot in der Weboberfläche (Kapitel 3.2) |
| `… devices … are no longer in the device file or the discovery memory` | so viele Geräte auf einmal entfernt das Add-on nicht ungefragt – Ursache prüfen oder in der Weboberfläche bestätigen (Kapitel 3.2) |
| Jemand hält einen Rollladen am Wandtaster an, und er fährt gleich darauf weiter | Bei einer Szene für das ganze Haus stehen die Befehle einige Sekunden in der Warteschlange. Wer in dieser Zeit stoppt, beendet nur die laufende Fahrt, der Befehl wird danach trotzdem ausgeführt. Noch einmal stoppen, sobald der Rollladen wieder fährt: Dieser Stopp gilt |
| Eine Automation gibt gleich nach dem Zentraltaster mehreren Rollläden eine Position, und die meisten fahren trotzdem ganz zu | Der Zentraltaster startet alle zugleich, ihre Startmeldungen kommen aber nacheinander an. Trifft eine erst nach dem Positionsbefehl ein, hat der Taster das letzte Wort. In der Automation zwei bis drei Sekunden warten (ab etwa 20 Rollläden mindestens drei) und erst dann die Position geben. Aktoren, die den Befehl nur quittieren, fahren auch dann erst ganz zu und danach auf die Position |
| Entities „nicht verfügbar“ | Add-on läuft nicht oder die Gateway-Verbindung steht nicht (Diagnose-Entity *Gateway-Verbindung*) |

## 10. Entities wieder entfernen

Die Anmeldungen der Geräte sind im Broker aufbewahrt (retained) und überdauern
eine Deinstallation des Add-ons – die Entities stehen dann in Home Assistant als
„nicht verfügbar“. Ganz entfernen: im MQTT Explorer die Zweige
`homeassistant/+/scs_bridge/…` und `scs_bridge/…` leeren (bei geänderter
`instance_id` bzw. geändertem `mqtt_base_topic` die entsprechenden Zweige). Das
betrifft ausschließlich dieses Add-on.
