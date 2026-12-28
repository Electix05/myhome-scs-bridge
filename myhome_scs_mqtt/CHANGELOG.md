# Changelog

## 1.28.1

Fehlerbehebungen für Rollläden, Raffstores, Heizung, Warteschlange und
Weboberfläche. An den Optionen, den MQTT-Topics und den `unique_id`s ändert sich
nichts – einzige Ausnahme sind Geräte, bei denen in der Gerätedatei ein Schlüssel
ohne Wert steht (siehe Gerätedatei).

Rollläden:

- **Umkehren während der Fahrt geht wieder.** Seit 1.27.0 war in Home Assistant
  der Pfeil in die Gegenrichtung gesperrt, bis der Rollladen stand: Die Position
  blieb auf 100 % bzw. 0 %, und dort gilt er als ganz offen bzw. ganz zu. Jetzt
  steht dort vom Losfahren an 99 % bzw. 1 %.
- **Eine kurze Überlastung des Gateways macht Rollläden nicht mehr für eine
  Viertelstunde „nicht verfügbar“.** Fragen, die das Add-on während und nach
  einer Fahrt stellt, zählen nicht mehr für das Stilllegen einer Adresse, ebenso
  wenig die Wiederholungen eines Lamellen-Impulses.
- **Geduldiger nach dem Halt:** Lehnt das Gateway die Frage nach der Position ab,
  kommt sie noch viermal statt einmal, mit Pausen von 3, 6, 12 und 24 Sekunden.
  Bisher stand ein geschlossener Rollladen dann bis zur nächsten Abfragerunde als
  offen da. Ebenso behoben: „offen, 2–4 %“ nach Fahrten von gut 30 Sekunden.
- **Wer am Wandtaster stoppt oder umkehrt, hat das letzte Wort.** Wurde ein
  Rollladen auf dem Weg zu einer Position von Hand angehalten oder in die
  Gegenrichtung gefahren, schickte ihn das Add-on trotzdem wieder zum alten Ziel,
  kaum dass er stand. Fuhr es die Position selbst an, fragte es noch drei Minuten
  lang jede Sekunde nach und hielt den Rollladen an der alten Stelle an, wenn ihn
  inzwischen jemand weiterfahren ließ. **Eine Automation, die auf den
  Zentraltaster hin mehreren Rollläden eine Position gibt, sollte deshalb zwei bis
  drei Sekunden warten** (Tab Dokumentation, Kapitel 9). Bei einer Szene für das
  ganze Haus stehen die Befehle einige Sekunden in der Warteschlange: Wer in dieser
  Zeit stoppt, muss es noch einmal tun, sobald der Rollladen wieder fährt.
- **Ein neues Ziel während der Fahrt gilt.** Bei Aktoren, die das Add-on immer
  selbst anfährt (`position_control: software`), fuhr der Rollladen zum alten Ziel
  weiter, wenn das neue genau dort lag, wo er gerade vorbeikam.
- **Am Ziel vorbei kommt er zurück.** Fährt das Add-on eine Position selbst an und
  ist der Bus gerade überlastet, sah es den Rollladen manchmal erst wieder, als er
  längst vorbei war, und ließ ihn dort stehen. Jetzt fährt er einmal zurück – auch
  wenn die gespeicherte Position nicht mehr gestimmt hatte.
- **Ein abgelehnter Fahrbefehl zu einer Zwischenstellung** wird wiederholt, statt
  nach zehn Sekunden aufzugeben.
- **Mehrere Rollläden zugleich auf eine Zwischenstellung:** Muss das Add-on sie
  selbst anfahren, weil ihr Aktor den Befehl nur quittiert, setzen sich jetzt alle
  nach wenigen Sekunden in Bewegung. Bisher warteten die übrigen, bis der erste am
  Ziel war. Dafür kann ab etwa fünf zugleich der Halt 5 bis 15 Prozent neben dem
  Ziel liegen, bei schnellen Motoren (volle Fahrt in höchstens 15 Sekunden) auch
  20 und mehr: Mehr Frames verträgt der Bus nicht.
- **Neustart während einer Fahrt:** Ein Rollladen ohne Positionsmeldung stand
  danach als „geschlossen“ da, auch wenn er gerade aufgefahren war. Mit
  eingetragener Fahrzeit oder `position_feedback: true` blieb er auf „öffnet“ bzw.
  „schließt“ stehen. Ein Aktor mit Fahrzeit und die Lamellen wissen jetzt auch
  nach einem Neustart, wo sie stehen; bisher begannen sie immer bei 50 %.
- **Ein Positionsbefehl bleibt nicht mehr liegen.** War die Stopp-Meldung der
  Fahrt davor verloren gegangen, fuhr mancher Rollladen erst Minuten später los,
  aus heiterem Himmel. Jetzt fragt das Add-on gleich nach, und spätestens nach
  drei Minuten verfällt der Befehl. Ging die Startmeldung verloren, fragt es beim
  Halt einmal nach, statt bis zur nächsten Abfragerunde den alten Stand zu zeigen.
- **0 % und 100 % laufen bis in die Endlage.** Fährt das Add-on eine Position
  selbst an, hielt es bisher schon bei 1 % bzw. 99 % an, und das letzte Prozent
  ließ sich danach nicht mehr nachholen.
- **Aktoren mit eingetragener Fahrzeit (`travel_time`)** fahren sofort los. Bisher
  wartete das Add-on bei jeder Zwischenstellung erst sechs bis sieben Sekunden auf
  eine Antwort, die so ein Aktor nie gibt. Sie werden nicht mehr nach zehn Minuten
  „nicht verfügbar“, Zwischenstellungen brechen nicht mehr nach zehn Sekunden ab,
  und ein Halt erscheint sofort. Meldet der Aktor seine Position selbst, gilt die
  Meldung und nicht die Uhr. „Offen, 0 %“ gibt es nicht mehr.
- **Aktoren ohne Positionsmeldung** wurden mit jeder Abfragerunde „geschlossen“,
  auch wenn sie offen waren. Jetzt bleibt der Zustand der letzten Fahrt stehen,
  und ein neues Gerät hat vor der ersten Fahrt gar keinen. **Steht ein solcher
  Rollladen nach dem Update noch falsch da, einmal öffnen oder schließen** –
  danach stimmt die Anzeige. Geht die Stopp-Meldung verloren, bleibt er höchstens
  drei Minuten auf „öffnet“ bzw. „schließt“ stehen, auch wenn die Abfragerunde
  abgeschaltet ist. Steht in der Gerätedatei für so einen Aktor trotzdem
  `position_feedback: true`, blieb er nach dem Schließen „offen“; auch das stimmt
  jetzt.

Raffstores (Lamellen):

- **Szenen mit Höhe und Lamellen** funktionieren. Home Assistant schickt beides
  zugleich, und der kurze Motorimpuls für die Lamellen beendete die Fahrt, kaum
  dass sie begonnen hatte. Jetzt drehen sich die Lamellen gut zwei Sekunden nach
  dem Halt.
- **Der Winkel stimmt auch, wenn viel los ist.** Die Dauer des Impulses zählte ab
  dem Befehl und nicht ab dem Augenblick, in dem er hinausging. Waren mehrere
  Raffstores zugleich an der Reihe oder schaltete dieselbe Szene noch ein paar
  Lichter, drehten sich die Lamellen zu weit oder gar nicht. Lehnt das Gateway den
  Impuls oder seinen Stopp ab, wiederholt ihn das Add-on. Lässt er sich gar nicht
  starten, zeigt Home Assistant den alten Winkel und nicht den gewünschten.
- **Kurzes Tippen am Wandtaster** dreht die Lamellen nur ein Stück. Bisher galten
  sie danach als ganz offen oder ganz zu, und der nächste Winkel aus Home
  Assistant lag um ebenso viel daneben. Ebenso, wenn jemand sie mitten in der
  Drehung stoppt.
- **Fährt der Raffstore gleich nach einem Lamellen-Befehl**, aus Home Assistant
  oder am Wandtaster, bemerkt das Add-on die Fahrt, sobald die Drehung (höchstens
  `tilt_time`) vorbei ist. Bisher konnte „offen“ stehen bleiben, obwohl er längst
  unten war.

Heizung:

- **Luftfeuchtigkeit und Lüfterstufe verschwinden nicht mehr mit jedem Neustart.**
  Das Add-on hielt die beiden Sensoren für Reste eines entfernten Geräts und nahm
  sie aus Home Assistant, bis die Zone wieder geantwortet hatte. Jetzt bleiben sie
  mit dem letzten Wert stehen, ebenso der Lüfterregler am Thermostat.
- **Nach einem Neustart zeigt keine Zone mehr „Heizen, 20 °C“**, bis der
  Thermostat geantwortet hat. Wer sie in diesen ersten ein, zwei Minuten
  einschaltete, schrieb dem Thermostat außerdem 20 °C als Sollwert statt des
  eingestellten.

Warteschlange und Neustart:

- **Licht wartet nicht mehr auf Rollläden.** Halten viele zugleich an, überholen
  Befehle jetzt die Fragen nach der Position. Bei 40 Rollläden verzögerte das
  einen Lichtschalter um bis zu sechs Sekunden.
- Lehnt das Gateway die Frage nach einer Position ab, die auch in der Abfragerunde
  an der Reihe gewesen wäre, wird sie dort nachgeholt statt vergessen.
- **Reißt die Verbindung zum Gateway während einer Abfragerunde ab**, fragt das
  Add-on danach auch die Geräte noch einmal, die schon an der Reihe gewesen waren.
  Bisher zeigten sie bis zur nächsten Runde den alten Stand, bei
  `poll_interval: 0` auf Dauer.
- **Nach einem Neustart von Home Assistant** meldet das Add-on ein Gerät, von dem
  es selbst noch nichts gehört hat, nicht mehr als „aus“. Der letzte bekannte
  Zustand bleibt stehen. (Bewegungsmelder ausgenommen: Sie beginnen mit „keine
  Bewegung“.)

Weboberfläche:

- **+ übernehmen** trägt einen CEN-Taster nicht mehr als CEN+ ein und bietet
  einen Schaltaktor aus der Liste nicht noch einmal als Licht an.
- **Schalten** und der Zustand daneben gehören zu der Adresse, die im Feld steht.
  Wurde sie geändert, schaltete der Knopf weiter die alte Lampe.
- **Heizungsaktoren und Kontakte mit gleicher Nummer** (Aktor 1 in zwei Zonen)
  werden beim Zustand, beim Entfernen und beim Zurückholen auseinandergehalten.
- Ein entfernter **Schaltaktor** kommt nicht mehr als Licht zurück.
- Der **Bus-Mitschnitt** läuft nach **Leeren** und einem Neustart weiter, statt
  leer zu bleiben. Wiederholt sich ein Frame, steht dort die Uhrzeit des letzten,
  und nach **Leeren** erscheint er wieder, sobald er noch einmal kommt.
- **Zwei Fenster zugleich:** Was im einen gespeichert wird, übernimmt das andere
  jetzt auch dann, wenn dort noch Änderungen offen sind. Bisher schrieb dessen
  nächstes Speichern den alten Stand zurück. Das gilt auch für eine Zeile, die
  dort entfernt und wieder zurückgeholt wurde.
- Eine Zeile, die gleich nach dem Speichern wieder entfernt wird, kommt nicht mehr
  zurück.
- Neue Zeilen erscheinen auch, wenn im **Suchfeld** noch etwas steht.
- Eine Adresse, die in einem zweiten Fenster wieder zugelassen wurde, verschwindet
  nicht mehr, sobald das erste speichert.
- Ein eigenes Feld mit einem Datum in der Gerätedatei (`montiert: 2024-05-01`)
  lässt die Seite nicht mehr leer, auch nicht als Schlüssel (`2024-05-01: Motor`).

Gerätedatei:

- **Ein Schlüssel ohne Wert gilt als nicht angegeben** (`who:`, `bus_prefix:`,
  `kind:`, `dimmer_speed:`). Bisher entstanden daraus Adressen und Befehle, die es
  nicht gibt. Eine Pumpe mit leerem `zone:` gehört zur Zentrale (Zone 0). **Ein
  CEN-Taster mit leerem `kind:` braucht jetzt `kind: cen`**, sonst gilt er als
  CEN+ und reagiert nicht mehr; bisher wirkte das leere Feld als CEN.
- `tilt_time: no` gilt nicht mehr als Fehler, der das Speichern sperrt.

Zu den deutschen Namen aus 1.28.0: Wer die Geräteliste früher schon gespeichert
hat, behält die Namen, die in der Gerätedatei stehen – auch englische Vorgaben wie
„Light 12“. Ein geleertes Namensfeld ergibt den deutschen Namen. Geräte, die das
Add-on selbst erkannt hat und die nie gespeichert wurden, heißen jetzt alle
deutsch; Dimmer und Rollläden mit Positionsmeldung waren englisch geblieben.

## 1.28.0

Auftritt, Optionen, Dokumentation und Sprache. Am Bus, an den MQTT-Topics und an
den `unique_id`s ändert sich nichts.

- **Icon und Logo** im Store und auf der Info-Seite. Die Beschreibung ist deutsch
  und sagt, was das Add-on tut; dazu der Link zum Repository.
- **Weniger Optionen im Tab Konfiguration.** Dort stehen nur noch die sieben, die
  fast jede Anlage braucht: `gateway_host`, `gateway_port`, `gateway_password`,
  `auto_discover`, `scan_on_start`, `poll_interval`, `log_level`. Alles andere
  (MQTT, `instance_id`, Gerätedatei, Umfang des Scans, Bremse, Reserve,
  `dead_after`, `gateway_auth`) ist ausgeblendet und kommt über den Schalter für
  ungenutzte optionale Optionen zurück. Die Standardwerte sind dieselben wie
  bisher. **Nach einem Update ändert sich nichts:** Was schon gespeichert ist,
  bleibt sichtbar und behält seinen Wert.
- **Deutsche Namen in Home Assistant.** Bisher gemischt, jetzt durchgehend:
  *Gateway-Verbindung*, *Leistung*, *Energie*, *Energie heute*, *Helligkeit*,
  *Bewegung*, *Taste 1*, *Szenario 1*. Ein Gerät ohne eigenen Namen heißt
  „Licht 12“ statt „Light 12“ (ebenso Rollladen, Schaltaktor, Kontakt, Taster,
  Melder, Energiezähler, Szenarienmodul), und das Modell in der Geräteinfo ist
  deutsch. Entity-IDs, Verlauf und Automationen bleiben, sie hängen an der
  `unique_id`. Ein Name aus der Gerätedatei oder aus Home Assistant bleibt
  ebenfalls.
- **Dokumentation neu gegliedert, nur noch für Nutzer:** Installation, Optionen,
  Weboberfläche, Buslast und Bremse, Bus-Scan, zweite Anlage, Diagnose-Werkzeug,
  MQTT-Topics, Fehlersuche, Entities entfernen. Der Umstieg vom Vorgänger-Add-on
  und der Messplan für den Hardware-Test stehen nicht mehr darin.
- Die Beschreibung von `mqtt_base_topic` nennt den Standard und warnt allgemein
  vor einem Präfix, das ein anderes Programm benutzt.

## 1.27.0

- **Rollläden: Öffnen und Schließen werden nicht mehr im Sekundentakt abgefragt.**
  Bisher fragte das Add-on während jeder Fahrt jede Sekunde die Position ab – auch
  bei einer Fahrt vom Wandtaster. Jetzt steht in Home Assistant „öffnet“ bzw.
  „schließt“, und erst wenn der Motor stehen bleibt, holt **eine** Abfrage die
  Position. Bis sie da ist, bleibt der Zustand „öffnet“/„schließt“ – so wird nie
  für einen Augenblick die Position von vor der Fahrt gemeldet. Meldet der Aktor
  seine Ankunft selbst (Positionsbefehl), entfällt auch diese Abfrage.
- **Sicherheitsnetz:** Geht die Stopp-Meldung verloren, sieht das Add-on alle
  30 Sekunden einmal nach, statt bis zur nächsten Abfragerunde „öffnet“ zu
  zeigen. Bleibt die Antwort nach dem Halt aus, fragt es einmal nach.
- **Aktoren ohne Positionsmeldung werden während der Fahrt gar nicht mehr
  gefragt.** Sie lehnen die Frage ab; im Sekundentakt gestellt, konnte das die
  Adresse mitten in der Fahrt als „stillgelegt“ erscheinen lassen.
- Unverändert: Eine Zwischenstellung, die das Add-on selbst anfahren muss
  (Regelkreis), fragt weiter jede Sekunde – sonst träfe sie das Ziel nicht.
- Die Weboberfläche zeigt bei einem fahrenden Rollladen nur „öffnet“/„schließt“.

## 1.26.0

Weboberfläche, zweiter Teil. Am Bus ändert sich nichts außer dem neuen Knopf
„Schalten“, der einen gewöhnlichen Schaltbefehl sendet.

- **Zustand je Gerät:** Neben dem Namen steht, was das Gerät gerade tut – an,
  aus, Helligkeit, Position, Temperatur, Leistung, stillgelegt. Ein Strich heißt,
  dass von der Adresse noch nichts über den Bus kam.
- **Knopf „Schalten“** bei Lichtern und Schaltaktoren: schaltet das Gerät um, um
  herauszufinden, welche Lampe an einer Adresse hängt. Der Befehl geht denselben
  Weg wie einer aus Home Assistant. Rollläden und Heizzonen haben den Knopf nicht.
- **Entfernte Adressen bleiben weg.** Bisher legte die Geräteerkennung eine
  gelöschte Zeile wieder an, sobald sich die Adresse am Bus meldete. Jetzt merkt
  sich das Add-on beim Speichern, was entfernt wurde (`ignored.json` in seinen
  Daten), auch über einen Bus-Scan hinweg. Die Karte „Ausgeblendete Adressen“
  zeigt sie; „zurückholen“ und „wieder zulassen“ nehmen es zurück.
- **Suchfeld** für Name oder Adresse; die Knöpfe bleiben beim Scrollen oben stehen.
- **Handy:** Aus jeder Tabellenzeile wird eine Karte mit beschrifteten Feldern.
- **Hell oder dunkel wie in Home Assistant:** Die Seite übernimmt die Farben des
  dort gewählten Themas statt der Einstellung des Betriebssystems.
- Neue Routen: `GET /api/live`, `POST /api/test`. `POST /api/devices` nimmt
  zusätzlich `ignored`, `GET /api/inventory` liefert es.

## 1.25.0

Die Weboberfläche sagt mehr und lässt weniger durch. Am Bus und an den
MQTT-Topics ändert sich nichts.

- **Kacheln statt Statuszeile.** Gateway, MQTT, Geräte, Bus, Warteschlange,
  Bremse und Bus-Scan stehen je in einer Kachel, der Rand zeigt grün, gelb oder
  rot. Stillgelegte Adressen stehen bei den Geräten, die Version unten rechts.
- **Die Geräteliste wird geprüft, bevor sie geschrieben wird** – mit denselben
  Geräteklassen, die die Gerätedatei beim nächsten Start lesen. Was die Prüfung
  besteht, kann beim Start nicht mehr als „nicht lesbar“ auffallen. Gefunden
  werden: eine Adresse doppelt (auch als Licht und als Schaltaktor – auf dem Bus
  dasselbe Gerät), eine Zeile mit Namen ohne Adresse (wurde bisher wortlos
  verworfen), Zeichen, die in keiner Adresse vorkommen, Schließer und Öffner
  zugleich, eine Weißtemperatur außerhalb 1000–20000 K oder Warm über Kalt, min
  über max bei Heizzonen, negative Zeiten. Die Seite zeigt Zeile und Feld rot und
  fragt bei jeder Änderung neu; gespeichert wird erst ohne Fehler. Das Add-on
  prüft beim Speichern selbst noch einmal (`422` mit der Fehlerliste).
- **Bus-Scan mit Fortschritt:** Balken in der Kachel, Scan-Knöpfe solange
  gesperrt, Meldung am Ende. Am Bus gefundene, noch nicht gespeicherte Geräte
  tragen das Kennzeichen „neu“.
- **Bus-Mitschnitt:** Die Liste springt nicht mehr alle drei Sekunden weg – sie
  steht, solange darin gescrollt oder markiert wird oder „Anhalten“ gedrückt ist.
  Dazu Filter und „Leeren“. Der Hinweistext versprach, eine Adresse lasse sich
  „direkt übernehmen“; den Knopf dafür gibt es jetzt („+ übernehmen“).
- **Ungespeicherte Änderungen** werden neben den Knöpfen angezeigt.
- Neue Routen: `GET /api/inventory` (Liste, Revision und neue Geräte in einer
  Antwort), `POST /api/check`. `/api/status` liefert `scan_progress`,
  `/api/frames` je Frame `id`, `section` und `where`.

## 1.24.1

- **Keine Warnung mehr zu Rollläden mit Lamellen.** Home Assistant meldet seit
  2026.12 für jeden Raffstore (`tilt_time`), dass `tilt_opened_value` und
  `tilt_closed_value` ab 2027.7 nicht mehr funktionieren. Das Add-on schickt beide
  nicht mehr mit; sie enthielten nur die Standardwerte 100 und 0. Eine schon
  protokollierte Warnung verschwindet mit dem nächsten Neustart von Home Assistant.
  Sonst bleibt alles, wie es war: Bus, MQTT-Topics, Geräte und Optionen arbeiten
  wie in 1.24.0.

## 1.24.0

Schutz vor verlorenen Geräten. Home Assistant vergisst eine Entity samt Namen,
Raum und Verlauf, sobald ihre Anmeldung im Broker gelöscht wird – und das Add-on
räumt bei jedem Start weg, was es nicht mehr kennt. An mehreren Stellen konnte
das Geräte treffen, die es noch gibt. Am Bus und an den MQTT-Topics ändert sich
nichts.

- **Ein Tippfehler löscht keine Geräte mehr.** Ein falsch geschriebener
  Abschnitt (`ligths:` statt `lights:`) oder ein Wert, den eine Geräteart nicht
  lesen kann (`travel_time: 25s`), ließ das Gerät bisher still weg – und beim
  Aufräumen verschwand es aus Home Assistant. Jetzt gilt die Geräteliste dann als
  unvollständig: Es wird nichts entfernt, bis der Fehler behoben ist. Dasselbe
  gilt für einen Eintrag im Gedächtnis der erkannten Geräte, der sich nicht lesen
  lässt.
- **Viele Geräte auf einmal entfernt das Add-on nicht mehr ungefragt.** Würde ein
  Start mehr als fünf Geräte aus Home Assistant nehmen, bleibt alles stehen: Im
  Protokoll und in der Weboberfläche steht, welche Geräte es wären, und erst der
  Knopf „Aus Home Assistant entfernen“ (zwei Klicks) räumt auf. So sieht kein
  normales Löschen aus, sondern ein Versehen – ein falscher Pfad in
  `devices_file`, ein Add-on, das ohne seine Daten umgezogen ist, eine
  abgeschaltete Geräteerkennung. Bis zu fünf Geräte gehen wie bisher ohne
  Nachfrage. Solange eine Bestätigung aussteht, startet auch kein automatischer
  Bus-Scan.
- **Die Weboberfläche speichert nie mehr eine veraltete Liste.** Die Seite zeigt
  eine Kopie der Geräteliste. Fand das Add-on danach weitere Geräte, schrieb
  „Speichern“ sie bisher aus Gerätedatei und Gedächtnis zugleich heraus. Jetzt
  lädt die Seite neu erkannte Geräte selbst nach; ein Speichern von einem alten
  Stand lehnt das Add-on ab, die Seite ergänzt die Liste und bittet um ein
  zweites Speichern. Ein Gerät, das genau während des Schreibens auftaucht,
  bleibt gemerkt.
- **Nach „Nur speichern“ zeigt die Seite, was gespeichert wurde.** Bisher brachte
  ein Neuladen die alte Liste zurück, und das nächste Speichern schrieb sie über
  die neue Datei. Dazu ein Hinweis, dass die Änderungen erst ab dem nächsten Start
  gelten, mit Knopf zum Neustarten.
- **Die ersetzte Gerätedatei bleibt erhalten.** Vor jedem Speichern aus der
  Weboberfläche liegt der vorherige Stand als `devices.yaml.bak` daneben, der
  letzte von Hand geschriebene zusätzlich als `devices.yaml.manual.bak` – mit
  allen Kommentaren, die die Seite nicht kennt.
- **Die Weboberfläche zeigt mehr:** ob der MQTT-Broker verbunden ist, warum die
  Geräteliste unvollständig ist und welches Aufräumen auf eine Bestätigung wartet.
  `/api/status` liefert dafür `revision`, `problems`, `purge_held` und
  `restart_pending`.

## 1.23.1

- **Die Weboberfläche zeigt keinen Schriftzug mehr im Hintergrund.** Sonst bleibt
  alles, wie es war: Bus, MQTT, Geräte und Optionen arbeiten wie in 1.23.0.

## 1.23.0

- **Das Add-on läuft jetzt mehrfach parallel** – eine Instanz je MyHome-Anlage,
  zwei Gateways in einem Home Assistant. Vorher kollidierten zwei Instanzen an
  drei Stellen: Sie meldeten sich beim Broker mit **derselben Client-ID** an
  (der Broker trennt dann abwechselnd beide – eine Endlosschleife), sie
  erzeugten für dieselbe Bus-Adresse **dieselbe `unique_id`**, und beim
  Aufräumen löschte jede Instanz die Anmeldungen der anderen.
- **Neue Option „Kennung dieser Instanz" (`instance_id`, Standard
  `scs_bridge`).** Sie steckt in jeder `unique_id`, im Discovery-Knoten und in
  der MQTT-Client-ID. Erlaubt sind Kleinbuchstaben, Ziffern und `_`; alles
  andere wird beim Start mit einer verständlichen Meldung abgewiesen. Die
  Kennung darf `myhome_scs_bridge` nicht enthalten – das alte Add-on „MyHome SCS
  MQTT Bridge" löscht jede Discovery-Nachricht, deren Topic diesen Text enthält.
- **Beim Standardwert bleibt alles, wie es war.** Alle `unique_id`s, Topics,
  Discovery-Knoten, Gerätekennungen und Client-IDs sind zeichengleich zu
  1.22.0 – eine laufende Installation behält ihre Entities und ihre Historie.
  Ein eigener Test hält die erzeugten Discovery-Nutzlasten dagegen.
- **Neue Option „Namenspräfix" (`name_prefix`, Standard leer).** Steht vor jedem
  Gerätenamen („Haus 2 Küche"). Leer = Namen unverändert. In der Gerätedatei
  bleibt der Name ohne Präfix stehen, sonst würde er beim Speichern aus der
  Weboberfläche immer länger.
- **Warnung bei halb umgestellter zweiter Instanz:** Weichen `instance_id`,
  `mqtt_base_topic` und `devices_file` nicht gemeinsam vom Standard ab, steht
  beim Start eine Zeile im Protokoll. Wer nur eine Instanz betreibt, kann sie
  ignorieren.
- **Die Weboberfläche sagt, zu welcher Instanz sie gehört.** Läuft eine zweite
  Instanz, beginnt die Statuszeile mit „Instanz Haus 2 · " (Namenspräfix, sonst
  `instance_id`); `/api/status` liefert das Feld `instance`. Bei einer einzigen
  Instanz mit Standardwerten bleibt die Zeile unverändert. Grund: Zwei
  Browser-Tabs sahen gleich aus – ein von Hand getippter Frame wäre in der
  falschen Anlage gelandet.
- **Dokumentation:** neues Kapitel „Zweite Anlage: Add-on mehrfach installieren"
  (`DOCS.md` 4) – Schritt für Schritt vom Kopieren des Ordners bis zu den
  Optionen, die sich je Instanz unterscheiden müssen.

## 1.22.0

- **Befehle haben immer Vorfahrt.** Die Bremse hält jetzt nur noch den eigenen
  Hintergrundverkehr zurück – Abfragerunde, Fähigkeits-Sonden und Bus-Scan. Ein
  Befehl aus Home Assistant wartet nie auf die Bremse, sondern höchstens auf die
  harte Obergrenze von fünf Frames pro Sekunde. Gemessen an der Anlage: Eine
  einzige nicht vorhandene Adresse ließ das Schalten einer echten Lampe
  sekundenlang dauern.
- **Neue Option „Reserve für Befehle“ (`command_reserve`, Standard 1,5
  Frames/s).** So viel vom Bus bleibt für Befehle frei; Abfragen und Scan dürfen
  nur den Rest nutzen. Damit kommt ein Tastendruck auch mitten im Bus-Scan
  durch – träge, aber er kommt durch.
- **Zwei Sender statt einem.** Vordergrund und Hintergrund der Warteschlange
  werden getrennt abgearbeitet. Vorher stand ein Befehl hinter dem Frame, das
  gerade auf die Bremse wartete – die zwei Spuren nützten nichts.
- **Die Bremse misst jetzt Überlast statt Einzelfehler.** Abgelehnte Frames
  lassen sie nur noch greifen, wenn sie von **mehreren verschiedenen Adressen**
  kommen. Eine einzelne nicht vorhandene Adresse kann die Anlage damit nicht
  mehr ausbremsen. Ausbleibende Antworten zählen unverändert – sie sind das
  ehrlichste Zeichen für einen überlasteten Bus.
- **Die Bremse löst sich schnell wieder.** Nach jedem störungsfreien Zeitfenster
  halbiert sich der Mindestabstand. Vorher brauchte es 20 quittierte Frames, um
  aus 2 s herauszukommen – nach dem Scan waren das fünf Minuten Nachlauf.
- **Tote Adressen werden stillgelegt.** Wird eine Adresse `dead_after`-mal
  hintereinander abgelehnt (Standard 3), fragt das Add-on sie nicht mehr ab,
  schreibt eine verständliche Warnung ins Protokoll und zeigt sie in Home
  Assistant als **nicht verfügbar**. Alle zehn Minuten klopft es einmal an;
  meldet sich die Adresse – auch von selbst über den Bus –, ist sie sofort
  wieder normal. **Befehle gehen trotzdem raus**, man darf es jederzeit
  versuchen. Die Weboberfläche zeigt in der Statuszeile, welche Adressen
  stillgelegt sind.
- **Der Bus-Scan blockiert die Bedienung nicht mehr.** Seine Abfragen gelten
  als Hintergrundverkehr und lassen damit die Reserve für Befehle frei –
  Schalten wird während eines Scans träge, funktioniert aber. **Nach dem Scan**
  wird die Hintergrund-Warteschlange geleert (die Abfragen darin sind Minuten
  alt, und der Scan hat ohnehin gerade alles abgefragt); die Abfragerunde
  startet erst 30 s später wieder. Die Weboberfläche schreibt während des Scans
  „Bus-Scan läuft – Schalten kann einige Sekunden dauern“ in die Statuszeile.
- **Die Abfragerunde tröpfelt statt zu schwallen.** Der Takt richtet sich jetzt
  nach `poll_interval` und der Anzahl der Abfragen: Eine Runde verteilt sich
  über die Hälfte des Intervalls (höchstens 5 s je Frame, mindestens 0,5 s).
  Gemessen an der Anlage: 40 Geräte ergeben 68 Abfragen, die vorher als
  34-Sekunden-Schwall mit zwei Frames je Sekunde rausgingen – unabhängig vom
  eingestellten Intervall. Genau das waren die Spitzen „60 gesendet, 180
  empfangen pro Minute“. Passt eine Runde nicht in die Hälfte des Intervalls,
  steht ein Hinweis im Protokoll, der ein längeres Intervall vorschlägt.
- **Ein Hintergrund-Frame ohne Antwort blockiert keinen Befehl mehr lange.**
  Abfragen geben nach 2 s auf statt nach 6 s. Grund: OpenWebNet kennt keine
  Frame-Kennung, deshalb kann eine Kommando-Sitzung immer nur einen Austausch
  gleichzeitig führen – der wartende Befehl stand hinter der stummen Abfrage.

## 1.21.1

- **Basis-Image auf Alpine 3.22 gehoben** (`ghcr.io/home-assistant/base:3.22`).
  Grund: Alpine 3.21 wird von Home Assistant nicht mehr neu gebaut und endet am
  01.11.2026 – künftige Sicherheitsaktualisierungen kämen dort nicht mehr an.
- **Python bleibt bei 3.12** (Alpine 3.22 liefert 3.12.14). Die Paketversionen
  in `requirements.txt` sind unverändert; für beide Architekturen (`amd64`,
  `aarch64`) gibt es weiterhin fertige Pakete, kompiliert wird nichts.
- **Kein Unterschied im Verhalten.** Am Programmcode wurde nichts geändert –
  Bus, MQTT, Weboberfläche und Geräte arbeiten wie in 1.21.0. Beim Aktualisieren
  baut Home Assistant das Add-on einmal neu; das dauert etwas länger als sonst,
  weil das neue Basis-Image geladen wird.

## 1.21.0

- **Farbige DALI-Leuchten (RGBW) und Tunable White.** In der Weboberfläche gibt
  es bei *Licht und Dimmer* zwei neue Häkchen **RGBW** und **TunableW** sowie
  die Felder **Warm (K)** und **Kalt (K)**. Home Assistant zeigt dann das
  Farbrad bzw. den Weißregler; die Helligkeit bleibt davon getrennt und läuft
  wie bisher über den Dimmer.
  - Farbe: `*#1*<Adresse>*#12*Farbton*Sättigung*100##` – Farbton in Grad,
    Sättigung in Prozent.
  - Weißtemperatur: `*#1*<Adresse>*#14*Wert##` mit Wert = 100 000 000 / Kelvin
    (2700 K = 37040). Standardbereich 2000 K bis 6200 K; eigene Befehle werden
    auf den eingestellten Bereich begrenzt.
- **„Einschalten samt Farbe“ schaltet zuerst ein.** Eine ausgeschaltete Leuchte
  ignoriert einen Farbbefehl und geht davon nicht an – gemessen an der Anlage.
- **Eine Leuchte, die von sich aus eine Farbe oder eine Weißtemperatur meldet,
  bekommt die Häkchen selbst** und wird in Home Assistant neu angemeldet, wie
  schon bisher beim Dimmer. Auch der Bus-Scan trägt sie ein.
- Nach einem Neustart fragt das Add-on Farbe und Weißtemperatur **einmal** ab,
  bis die Leuchte geantwortet hat – als Sonde. Eine Ablehnung durch das Gateway
  löst die Bremse nie aus; bleibt die Antwort ganz aus, zählt das wie bei jedem
  anderen Frame. Im Ruhebetrieb entsteht dadurch keine zusätzliche Buslast.
- Die Gerätetabelle der Weboberfläche lässt sich auf schmalen Bildschirmen
  seitlich schieben, statt die Felder zusammenzuquetschen.

## 1.20.0

Erste Version der Neufassung **MyHome SCS Bridge**. Sie ist ein eigenes Add-on
(Slug `myhome_scs_bridge`) und läuft neben der bisherigen *MyHome SCS MQTT
Bridge* 1.17.0, ohne ihr in die Quere zu kommen: eigenes Basis-Topic
`scs_bridge`, eigene `unique_id`s (`scs_bridge_…`), Discovery unter dem eigenen
Knoten `homeassistant/<Typ>/scs_bridge/…`, eigene Gerätedatei und eigene
MQTT-Client-ID. Geräte und Verhalten am Bus entsprechen dem Bestand; neu
geschnitten ist der Code darunter.

- **Die Buslast regelt eine einzige Stelle.** Obergrenze (fünf Frames pro
  Sekunde, Spitzen bis zehn) und Bremse sitzen zusammen im Gateway und gelten
  für alles, was das Add-on sendet – Befehle, Abfragen, Keepalive **und den
  Bus-Scan**, der die Bremse bisher umging. Die strengere Regel gewinnt, die
  Wartezeiten addieren sich nicht.
- **Die Bremse greift erst bei einer Häufung**: Standard sind drei abgelehnte
  oder unbeantwortete Frames innerhalb von drei Sekunden. Eine einzelne nicht
  vorhandene Adresse, die bei jeder Abfrage abgelehnt wird, bremst nicht mehr
  alles aus. Abgelehnte Fähigkeits-Abfragen zählen weiterhin nie. Beide Werte
  sind vorläufig und über die Optionen `bus_brake_threshold` und
  `bus_brake_window` einstellbar. Nach einem Wiederverbinden startet die
  Verbindung ohne Bremse.
- **Abgelehnte und unbeantwortete Frames werden gezählt** – dauerhaft sichtbar
  als Diagnose-Sensoren „Abgelehnte Frames“ und „Unbeantwortete Frames“, in der
  Weboberfläche und unter `/api/status`, zusammen mit der aktuellen Bremse.
- Mit `log_level: debug` steht zu jedem Frame im Protokoll, wie lange er in der
  Warteschlange stand und wie lange es bis zur Antwort dauerte. Jede
  Protokollzeile trägt die Uhrzeit auf die Millisekunde.
- **Weboberfläche** wie gehabt. Sie nimmt nur noch Verbindungen über Home
  Assistants Ingress an,
  prüft Eingaben (ein leerer oder kaputter Speichervorgang leert die
  Gerätedatei nicht mehr) und startet das Add-on nur nach **bestätigtem**
  Speichern neu – bisher hieß es auch bei einem Fehler „Gespeichert“.
- **Speichern und „Speichern & neu starten“ halten den Bus nicht mehr an.**
  Beides lief bisher in der Hauptschleife: Solange die Datei geschrieben wurde
  oder der Supervisor antwortete (bis zu zehn Sekunden), kam kein Frame an.
- **Gleiche Nummer, anderes Gerät:** Aktor 1 zweier Heizzonen (`8#1`, `9#1`)
  und Kontakt 1 neben IR-Schnittstelle 1 (`31`, `41`) werden nicht mehr als
  doppelt verworfen; sie bekommen eigene Topics (`pump/8_1`, `contact/4_1`).
- Eine Entity mit fehlerhaften Einstellungen hält die regelmäßige Abfrage der
  übrigen Geräte nicht mehr auf.
- Home Assistant sieht eine Entity nur noch als verfügbar, wenn das Add-on
  läuft **und** die Verbindung zum Gateway steht.
- Eine fehlerhafte Gerätedatei räumt nichts mehr im Broker weg.
- Nur noch `aarch64` und `amd64`, wie von Home Assistant unterstützt; das
  Basis-Image steht fest im `Dockerfile`.
