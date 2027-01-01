# RIKA Regulator

🇬🇧 [English version](README.md) · 🇫🇷 [Version française](README.fr.md)

Intelligente Regelung eines **RIKA-Pelletofens** in Home Assistant, aufbauend auf der
Integration [Rika Firenet](https://github.com/antibill51/rika-firenet-custom-component).

Im Komfortmodus arbeitet ein RIKA-Ofen als einfacher Ein/Aus-Thermostat: Er startet bei
`Sollwert − Hysterese`, heizt bis `Sollwert + Hysterese` und schießt darüber hinaus.
RIKA Regulator macht Home Assistant zum Thermostat und **moduliert die Leistung**, um den
Sollwert sanft zu erreichen und zu halten – mit weniger Ein/Aus-Zyklen und weniger Pellets.

<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/main.png" width="260" alt="Hauptansicht">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/curves.png" width="260" alt="Temperatur- und Leistungskurven">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/regulation.png" width="260" alt="Regelung">
</p>
<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/pellets.png" width="260" alt="Pellets und Außentemperatur">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/settings.png" width="260" alt="Einstellungen">
</p>
<p align="center"><sub>Das komplette Dashboard aus dem Ordner examples (hier mit französischen Beschriftungen; deutsche und englische Version enthalten).</sub></p>

## Funktionen

- **Von HA gesteuerter manueller Modus**: Die gesendete Leistung wird tatsächlich angewendet.
- **Start / Stopp mit Hysterese**, minimale Heiz- und Pausendauer.
- **100 % für 5 Minuten nach jedem Start** (Reinigung des Brenntopfs), danach Modulation.
- **Vorausschauende Modulation** anhand der *vorhergesagten* Temperatur, mit einem Band um
  den Sollwert: Der Ofen drosselt *bevor* der Sollwert erreicht ist.
- **Nachheizen** mit 100 %, wenn der Abstand zum Sollwert groß ist (morgens), mit Rampe.
- **FireNet-Vorrang**: Jede Änderung in der FireNet-App oder am Ofen wird erkannt, und die
  Regelung zieht sich zurück. HA übernimmt wieder beim nächsten Zeitplanwechsel, nach einer
  Höchstdauer oder sobald Sie in HA eingreifen.
- **Modi**: Auto (Zeitplan), Komfort, Eco, Homeoffice (endet automatisch zur gewählten
  Uhrzeit, standardmäßig 17:30), Urlaub. **Boost**-Schalter.
- **Rückkehr aus dem Urlaub**: Datum und Uhrzeit der Rückkehr vor der Abreise einstellen; der
  Urlaubsmodus endet von selbst (zurück auf Auto) und mit dem vorausschauenden Start hat das
  Haus bei Ihrer Ankunft den Komfort-Sollwert. Im Urlaubsmodus behält eine Änderung über
  FireNet (z. B. bei früherer Rückkehr) **24 h** statt 3 h Vorrang, auch über Zeitplanwechsel
  hinweg; danach übernimmt Home Assistant wieder.
- **Ein/Aus-Hauptschalter**: aus = Ofen aus und nichts startet ihn mehr (Zeitplan,
  vorausschauender Start, Boost), bis er wieder eingeschaltet wird. Ein Start über die
  FireNet-App bleibt möglich.
- **Sichere Rückgabe**: Beim Ausschalten der Regelung übernimmt wieder der Komfort-Thermostat
  des Ofens (im manuellen Modus stoppt ein RIKA nie von selbst).
- Einrichtung über die Oberfläche, auf Deutsch, Englisch und Französisch; Diagnosedaten
  zum Herunterladen.

## Voraussetzungen

- Home Assistant 2024.11 oder neuer.
- Die Integration [Rika Firenet](https://github.com/antibill51/rika-firenet-custom-component).

## Installation

1. **Home Assistant 2026.11 und neuer:** **Einstellungen → Marketplace → Über Link hinzufügen**
   → `https://github.com/leregis35/rika-regulator` (Kategorie **Integration**), dann installieren.
   **Ältere Versionen:** HACS → ⋮ → **Benutzerdefinierte Repositories** → gleiche Adresse,
   Kategorie **Integration**, installieren und Home Assistant neu starten.
2. **Einstellungen → Geräte & Dienste → Integration hinzufügen → RIKA Regulator**:
   Ofen wählen, vorausgefüllte Entitäten prüfen, dann den Schalter **Regelung** einschalten.

## Komfort-Zeitplan

Die Integration hat einen **integrierten Wochenzeitplan**: eine Zeile pro Tag mit den
Komfortzeiten, z. B. `06:00-08:30, 17:30-22:30` (**Konfigurieren**, 2. Schritt). Im Modus
**Auto** gilt in diesen Zeiten der Komfort-Sollwert, außerhalb der Eco-Sollwert; ein leerer Tag
= ganztägig Eco. Standard: Wochentage `06:00-08:30, 17:30-22:30`, Wochenende `07:30-23:00`.
Der Sensor **Komfortzeit** zeigt die aktuelle Phase und den nächsten Wechsel.

Lieber den grafischen Editor des Home-Assistant-Helfers *Zeitplan*? Wählen Sie ihn in den
Optionen als **Externer Zeitplan**: Er ersetzt dann den integrierten Zeitplan. Jeder Block kann
ein Datum `mode` tragen („Weitere Optionen“ → Zusätzliche Daten): Ein Block ohne `mode` oder mit
`mode: comfort` (oder `confort`) ist eine Komfortzeit, jeder andere Wert (`night`, `eco`…) zählt
als Eco. Ein rund um die Uhr aktiver Zeitplan mit `comfort`- und `night`-Blöcken funktioniert
also, vorausschauender Start inklusive.

## Vorausschauender Start (Lernen)

RIKA Regulator **lernt, wie schnell sich Ihr Raum aufheizt**: Bei jedem Ofenstart (durch die
Integration, ein YAML-Paket oder FireNet im manuellen Modus) misst er die Zündverzögerung (bis
zum ersten +0,2 °C) und die mittlere Aufheizrate bis Sollwert − 0,2 °C, zusammen mit der
Außentemperatur. Anstiege unter 0,8 °C und solche im Komfortmodus des Ofens werden ignoriert.
**Das Lernen funktioniert auch bei ausgeschalteter Regelung.**

Mit dem Schalter **Vorausschauender Start** (standardmäßig aus) startet der Ofen im Modus Auto
*vor* der Komfortzeit, damit der Raum zur geplanten Uhrzeit den Sollwert (− 0,2 °C) erreicht:
`Start = Beginn der Komfortzeit − (Zündverzögerung + Abstand ÷ gelernte Rate)`, begrenzt durch den
**max. Vorlauf** (standardmäßig 3 h). Ziel ist der Beginn der nächsten Komfortzeit des Zeitplans
(integriert oder extern): Jeder Tag folgt seinem eigenen Zeitplan. Ohne Lerndaten: 1 °C/h und
30 min Zündung; ab 4 Anstiegen über mindestens 3 °C Außentemperatur-Unterschied folgt die Rate
dem Wetter (nur wenn sie bei Kälte langsamer ist).

## Gelernter vorzeitiger Stopp

Nach einem Stopp heizt die im Ofen gespeicherte Wärme den Raum weiter, besonders bei mildem
Wetter (gemessen: +0,0 °C bei 2 °C draußen, bis +1,1 °C bei 11 °C). RIKA Regulator lernt diesen
Anstieg bei jedem Stopp und schaltet den Ofen mit **Gelernter vorzeitiger Stopp** (standardmäßig
an) entsprechend früher ab, mindestens 0,1 °C über dem Sollwert. Der Sensor **Gelernter Anstieg
nach dem Stopp** zeigt den Wert und den angewendeten Versatz.

Die Sensoren **Gelernte Aufheizrate** und **Uhrzeit des vorausschauenden Starts** zeigen, was
die Integration tun würde, auch bevor die Funktion eingeschaltet ist.

## Einstellungen der Leistungskurve

Die gesamte Leistungskurve wird auf der Geräteseite im Bereich Konfiguration eingestellt:

| Einstellung | Standard |
|---|---|
| Maximale / minimale Leistung | 80 % / 50 % |
| Trägheitsvorhersage | 30 min |
| Modulationsband | 1,0 °C (mit gelerntem vorzeitigem Stopp wird die Mindestleistung 0,1 °C vor dem Stopppunkt erreicht) |
| Hysterese | 0,5 °C |
| Minimale Heiz- / Pausendauer | 30 min / 15 min |
| Startleistung / Dauer | 100 % / 5 min |
| Nachheiz-Abstand / Nachheizleistung | 1,5 °C / 100 % (aus, wenn Nachheizleistung = maximale Leistung) |
| Max. Dauer FireNet-Vorrang | 3 h |

- Überschwingen nach dem Aufheizen → Trägheitsvorhersage erhöhen oder maximale Leistung senken.
- Der Raum pendelt sich unter dem Sollwert ein → minimale Leistung etwas erhöhen.
- Minimale Leistung nicht unter 45–50 % einstellen: lange Stunden mit sehr geringer Leistung
  verschmutzen den Brennraum.

## Dashboard

[`examples/dashboard-rika-de.yaml`](examples/dashboard-rika-de.yaml): das komplette Dashboard,
schwarz mit orangen Flammen (Ein/Aus-Hauptschalter, Thermostatkarte, Modustasten, Sollwerte mit
+/−, Zeitplan, Pellet- und Temperaturdiagramme, Leistungskurven, technischer Zustand,
Einstellungen). Benötigte Karten: `button-card`, `card-mod`, `layout-card`, `apexcharts-card`
und `browser_mod`. Ersetzen Sie `my_stove` durch den Namen Ihres Ofens und
`sensor.outdoor_temperature` durch Ihren Außenfühler. Für den Flammenhintergrund kopieren Sie
[`examples/rika_background.png`](examples/rika_background.png) nach
`/config/www/rika_background.png` (optional: ohne Bild wird ein schwarzer CSS-Hintergrund mit
orangem Schein angezeigt).

Die Entitäts-IDs hängen vom Namen und von der Sprache ab, mit der die Integration hinzugefügt
wurde; prüfen Sie sie unter Einstellungen → Geräte & Dienste.

## Pelletvorrat (3D-Behälter)

<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/hopper.png" width="520" alt="Pelletbehälter in 3D">
</p>

Ein optionales Home-Assistant-Package schätzt die verbleibenden Pellets; das komplette
Dashboard zeigt sie als 3D-Behälter. Im Behälter ist kein Sensor nötig: Der Vorrat wird aus
dem FireNet-Verbrauchszähler berechnet und mit einem Faktor korrigiert, der aus Ihren
Nachfüllungen gelernt wird.

1. Kopieren Sie [`examples/pellet_stock/pellet_stock_de.yaml`](examples/pellet_stock/pellet_stock_de.yaml)
   nach `/config/packages/`, stellen Sie Ofennamen, Behälterkapazität (Standard 40 kg),
   Sackgewicht und Warnschwelle ein und starten Sie neu.
2. Füllen Sie den Behälter randvoll und drücken Sie **Behälter voll**.
3. Drücken Sie bei jedem Nachfüllen **Sack eingefüllt** für einen ganzen Sack oder passen Sie
   **Eingefüllt seit letzter Vollfüllung** an. Ist der Behälter randvoll, drücken Sie
   **Behälter voll**.

Der Faktor gilt, sobald FireNet zwischen Vollfüllungen 60 kg gezählt hat. Bei 30 % wird eine
Meldung gesendet (standardmäßig in Home Assistant; die Datei erklärt, wie Sie sie auf dem Handy
erhalten). Der Füllstand ist eine Schätzung, die Behälterform ist schematisch.

## Haftungsausschluss

Diese Integration sendet Befehle an ein Heizgerät. Sie ersetzt nicht die Sicherheitsfunktionen
des Ofens. Nutzung auf eigene Gefahr; beobachten Sie ihr Verhalten in den ersten Tagen.
