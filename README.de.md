[English](README.md) | **Deutsch**

# NetBox Dependencies

[NetBox](https://github.com/netbox-community/netbox)-Plugin, mit dem du die Abhängigkeiten zwischen
**Geschäftsprozessen, Applikationen, VMs, Clustern, Netzwerk und Stromversorgung** dokumentierst. Darauf bauen zwei
Auswertungen auf: *Was ist betroffen, wenn diese Objekte ausfallen oder gewartet werden?* und *Wovon hängt dieses
Objekt ab?*

Gedacht für den Betrieb, in dem diese Fragen regelmäßig auftauchen:

- **Patch- und Updateplanung:** Was ist betroffen, wenn dieser Switch oder Host gewartet wird?
- **Notfallplanung (BCM):** Welche Prozesse fallen aus, in welcher Reihenfolge erfolgt der Wiederanlauf?
- **NIS2 / ISMS:** Wie wirken sich Infrastrukturausfälle auf kritische Prozesse aus – nachvollziehbar und versioniert.
- **Backup-Planung:** Welche Systeme stehen hinter Prozessen mit RPO-Anforderungen?

## Funktionen

**Datenmodell**

| Objekt | Zweck |
|---|---|
| Geschäftsprozess | Prozess mit BIA-Kennzahlen (RTO, RPO, MTPD), Verantwortlichem und NIS2-Relevanz. Die RTO darf die MTPD nicht überschreiten. |
| Applikation | Fachanwendung oder IT-Dienst |
| Redundanzgruppe | „Mindestens N von M Mitgliedern müssen verfügbar sein“, z. B. ein Switch-Paar (Mitglieder: Geräte, VMs, Cluster, Leitungen) |
| Abhängigkeit | Gerichtete Kante „Quelle benötigt Ziel“ mit Typ (läuft auf, benötigt, authentifiziert über, Daten von, Strom/Klima) und Kritikalität (hart / degradiert / keine) |

- Jede Abhängigkeit gibt es nur einmal je Quelle, Ziel und Typ.
- Objekte, die in einer Abhängigkeit verwendet werden, lassen sich nicht löschen (zuerst die Abhängigkeit entfernen).
- Quellen und Ziele: Geräte, VMs, Cluster, Leitungen, Unterverteilungen, Stromkreise, Applikationsdienste,
  Geschäftsprozesse, Applikationen und Redundanzgruppen.

**Impact-Analyse** (*Abhängigkeiten → Impact-Analyse* oder der Button auf der Seite eines Geräts, einer VM, eines
Clusters …): Objekte und Szenario (Ausfall oder Wartung) wählen. Das Ergebnis zeigt die betroffenen Geschäftsprozesse,
Applikationen und weiteren Objekte mit der Stufe *Ausfall* oder *degradiert* und dem Grund, Hinweise zu HA-VMs
(Neustart / Live-Migration) und Befunde zur Datenqualität; mit CSV-Export. Die Ausbreitung berücksichtigt:

- **Strom:** Unterverteilung → Stromkreis → Netzteil; eine PDU zählt als Quelle.
- **Netzwerk:** Ein Gerät fällt aus, wenn es keinen Weg zu einem Core-Gerät mehr hat. Das wird live aus Verkabelung
  (auch über Patchpanels), Virtual Chassis und VPN-Tunneln abgeleitet – für Switches sind keine Gruppen oder Abhängigkeiten nötig.
  Voraussetzung sind die Core-Rollen in den [Einstellungen](#einstellungen); ohne sie gilt ein Gerät nur dann als isoliert,
  wenn alle direkten Gegenstellen ausgefallen sind.
- **Netzgrenzen:** Zwei Switches, die nur über Access-Ports verbunden sind (802.1Q-Modus, z. B. um ein einzelnes VLAN durch
  ein anderes Netz zu leiten), gelten als getrennte Netze. Der andere Switch und alles dahinter wird nicht verfolgt.
  Sperrt eine Firewall den Verkehr zwischen zwei Ports, markierst du das Interface mit einem Tag, z. B. den DMZ-Port eines
  VPN-Routers: Der Router ist dann kein Weg von der DMZ zum Core.
- **VPN-Tunnel:** Ein *aktiver* Tunnel zwischen zwei Geräte-Interfaces verbindet diese wie ein Kabel, eine Außenstelle hängt
  also von den VPN-Routern an beiden Enden ab. Hub und Spoke: nur Hub ↔ Spoke. Der Tunnel fällt auch aus, wenn alle an einem
  Ende dokumentierten Leitungen ausgefallen sind. Beide VPN-Router und die Switches dahinter brauchen eine weiterleitende Rolle.
- **Teilausfälle:** Der Verlust eines von mehreren Uplinks oder Netzteilen wird als *degradiert* gemeldet.
- **Stack-Wartung:** Bei geplanter Wartung werden die Mitglieder eines Virtual Chassis einzeln oder gemeinsam betrachtet.
- **Cluster-Quorum:** Mehrheit der Hosts, optional mit QDevice-Stimmen.
- **VMs:** Eine VM mit eingetragenem Host ist an diesen gebunden, eine VM nur mit Cluster ist eine HA-VM.
- **Redundanzgruppen:** Die Stufe hängt von der geforderten Mindestzahl aktiver Mitglieder ab.
- **Abhängigkeitskanten:** Die Kritikalität bestimmt, was weitergegeben wird.

**Redundanzprüfung** (*Abhängigkeiten → Redundanzprüfung*, mit CSV-Export) findet fehlende oder nur scheinbare Redundanz:

- einzelne Ausfallpunkte bei Strom (Unterverteilung, Stromkreis, USV, PDU) und Netzwerk (Switch, VPN-Router,
  Leitung eines Tunnels) samt abhängiger Geräte
- Geräte mit mehreren Netzteilen an einer gemeinsamen Quelle, mit nur einem Netzteil oder mit Netzteilen ohne
  dokumentierte Quelle
- weiterleitende Geräte ohne dokumentierten Weg zum Core

**Abhängigkeitsbaum** (Button an jedem unterstützten Objekt): mehrstufig, was das Objekt *benötigt* und *von wem es
benötigt wird*, optional mit den direkten Kabelverbindungen.

**Detailseiten** von Geräten, VMs, Clustern, Leitungen, Unterverteilungen, Stromkreisen und Diensten zeigen links eine
kompakte Karte *Abhängigkeiten* (Anzahl, Impact-Analyse) und einen Tab *Abhängigkeiten* mit den direkten Abhängigkeiten
und Buttons für Baum, Impact-Analyse und „Abhängigkeit hinzufügen“. Bei Geräten zeigt der Tab zusätzlich, was aus der
Dokumentation abgeleitet wird: Uplinks, Stromquellen und einzelne Ausfallpunkte.

**Berechtigungen werden beachtet:** Die Analyse rechnet immer auf der gesamten Infrastruktur, Objekte ohne
Leseberechtigung werden aber nie angezeigt – nur ihre Anzahl.

## Voraussetzungen

- NetBox **4.7** oder neuer

## Installation

Das Plugin liegt nicht auf PyPI. Installiert wird aus dem GitHub-Release-Archiv – das funktioniert ohne `git`, auch im
netbox-docker-Image. `v2.5.0` ggf. durch das gewünschte [Release](https://github.com/carstenviell/netbox-dependencies/releases)
ersetzen.

**NetBox aus dem Quellcode (systemd):**

```bash
sudo /opt/netbox/venv/bin/pip install https://github.com/carstenviell/netbox-dependencies/archive/refs/tags/v2.5.0.tar.gz

# bleibt bei NetBox-Upgrades erhalten (upgrade.sh installiert local_requirements.txt neu)
echo "https://github.com/carstenviell/netbox-dependencies/archive/refs/tags/v2.5.0.tar.gz" | \
  sudo tee -a /opt/netbox/local_requirements.txt
```

**netbox-docker:** in `plugin_requirements.txt`

```text
https://github.com/carstenviell/netbox-dependencies/archive/refs/tags/v2.5.0.tar.gz
```

und in `Dockerfile-Plugins` (aus dem `netbox`, `netbox-worker` und `netbox-housekeeping` per `docker-compose.override.yml` gebaut werden):

```dockerfile
FROM netboxcommunity/netbox:v4.7
COPY ./plugin_requirements.txt /opt/netbox/
RUN /usr/local/bin/uv pip install -r /opt/netbox/plugin_requirements.txt
```

Plugin aktivieren in der `configuration.py` (Docker: `configuration/plugins.py`):

```python
PLUGINS = [
    # ...
    'netbox_dependencies',
]
```

Migrationen anwenden und neu starten:

```bash
cd /opt/netbox/netbox
sudo /opt/netbox/venv/bin/python manage.py migrate
sudo systemctl restart netbox netbox-rq
```

Docker: `docker compose build --no-cache && docker compose up -d` – die Migrationen laufen beim Start automatisch.

### Einstellungen

*Abhängigkeiten → Einstellungen* (nur Superuser; Änderungen stehen im Changelog):

| Einstellung | Bedeutung | Standard |
|---|---|---|
| Core-Rollen | Geräterollen, die der Bezugspunkt des Netzwerks sind | leer = Netzwerk-Abhängigkeiten werden nicht abgeleitet |
| Weiterleitende Rollen | Geräterollen, die Verkehr in Richtung Core weiterleiten, z. B. Distribution- und Access-Switches oder Firewalls und VPN-Router mit Netzen dahinter. Alle anderen Geräte sind Endpunkte: Ein Server mit zwei Netzwerkkarten ist kein Umweg. | leer |
| Access-Ports zwischen Switches | Kabel zwischen zwei Core- oder weiterleitenden Geräten sind eine Netzgrenze, wenn *beide Enden* oder *mindestens ein Ende* im 802.1Q-Modus *Untagged* (Access) stehen, oder sie werden *immer verfolgt*. Bei LAG-Mitgliedern zählt der Modus des LAG. Server und Clients an Access-Ports sind nicht betroffen. | beide Enden |
| Tag für Netzgrenzen | Interfaces mit diesem Tag sind eine Netzgrenze zwischen zwei Core- oder weiterleitenden Geräten, unabhängig von der Einstellung für Access-Ports. Ein markiertes Ende genügt; bei LAG-Mitgliedern zählt auch ein Tag am LAG. Server und Clients sind nicht betroffen. Der ausgewählte Tag kann nicht gelöscht werden. | leer |
| Stack-Wartung | Mitglieder eines Virtual Chassis werden *einzeln* gewartet oder der *ganze Stack* startet neu | einzeln |
| Ausnahmen Stack-Wartung | Virtual Chassis, für die das Gegenteil gilt | leer |
| Teilausfälle melden | Verlust eines von mehreren Uplinks oder Netzteilen gilt als *degradiert* | an |
| QDevice-Stimmen, Tag für VMs ohne HA | Vorbelegung der Impact-Analyse | 0 / leer |

### Berechtigungen

| Aufgabe | Berechtigung |
|---|---|
| Impact-Analyse, Redundanzprüfung, Abhängigkeitsbaum, Bereich auf Detailseiten | `netbox_dependencies.view_dependency` |
| Modell ansehen / pflegen | `view` / `add` / `change` / `delete` auf Geschäftsprozess, Applikation, Redundanzgruppe (Mitglied), Abhängigkeit |

Ergebnisse enthalten nur Objekte, die der Benutzer sehen darf (Objektberechtigungen gelten).

### Upgrade

Neues Release-Archiv installieren (auch in `local_requirements.txt` bzw. `plugin_requirements.txt` anpassen), danach
`migrate` und Neustart (Docker: neu bauen).

**Auf 2.2:** Unter *Abhängigkeiten → Einstellungen* die Core- und weiterleitenden Rollen setzen und die Impact-Analyse mit
den Erwartungen vergleichen. Redundanzgruppen und Abhängigkeiten, die nur das Switch-Netz beschreiben, sind danach
überflüssig und können gelöscht werden. Das Plugin löscht sie nie selbst, sie gelten weiter.

### Umstieg von 1.x (Custom Objects + Custom Scripts)

Version 1.x war kein Plugin: Sie nutzte [NetBox Custom Objects](https://github.com/netboxlabs/netbox-custom-objects) und
zwei Custom Scripts. 2.0 bringt eigene Modelle mit; die Daten übernimmt ein Management-Command (ohne `--commit` nur
Trockenlauf, idempotent, die Custom Objects bleiben unverändert):

```bash
sudo /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py import_custom_objects            # Trockenlauf
sudo /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py import_custom_objects --commit   # übernehmen
```

Danach die alten Custom Scripts und Custom Links entfernen; die Custom Object Types löschen, sobald der Import geprüft
ist. Andere Plugins, die das alte Script verlinken, müssen die neue URL nutzen (siehe unten).

### Schnittstelle für andere Plugins

Die Impact-Analyse lässt sich vorbelegt öffnen:
`/plugins/dependencies/impact/?scenario=outage|maintenance&device=<id>&virtualmachine=<id>&cluster=<id>&powerpanel=<id>&powerfeed=<id>&circuit=<id>`
(Parameter dürfen sich wiederholen). [netbox-patch-management](https://github.com/carstenviell/netbox-patch-management)
nutzt das.

## Sprache

Die Oberfläche ist englisch, eine deutsche Übersetzung wird mitgeliefert. Angezeigt wird die Sprache, die der Benutzer
in NetBox gewählt hat (*Profil → Einstellungen → Sprache*); für Sprachen ohne Übersetzung erscheint Englisch.

## Konventionen

1. **Bindung von VMs:** Ist bei einer VM ein Host eingetragen, ist sie an diesen gebunden (kein HA oder
   Hostfixierung). Ist nur der Cluster eingetragen, ist sie eine HA-VM. Davon hängt die Impact-Analyse ab.
2. **Redundanzgruppen** sind nur für Redundanz da, die nicht in der Verkabelung steckt, z. B. zwei Domain Controller oder
   ein Firewall-HA-Paar. Switch-Netze werden aus Verkabelung und Virtual Chassis abgeleitet.
3. **Keine doppelten Kanten:** VM → Cluster, Host → Cluster, Verkabelung und Strom liest das Plugin aus den
   NetBox-Kernobjekten; dafür keine Abhängigkeiten anlegen.

```
Geschäftsprozess "Abrechnung"
  └─ benötigt [hart] → Applikation "ERP"
        ├─ läuft auf [hart] → VM "erp01" ─→ Cluster ─→ Hosts ─→ Netzwerk und Strom (abgeleitet)
        └─ authentifiziert über [hart] → Applikation "Active Directory"
              └─ läuft auf [hart] → Redundanzgruppe "DCs" (min. 1 von 2)
```

## Grenzen

- **Nur der physische Weg:** VLANs, Spanning Tree, Routing und Bandbreite werden nicht geprüft, Funkstrecken zählen nicht.
  Reine Management-Interfaces sind kein Datenweg.
- **Netzgrenzen (Access-Ports):** Das Netz hinter einer Grenze braucht ein eigenes Gerät mit Core-Rolle, sonst erscheint es
  als Befund. Geräte, die nur über das durchgeleitete VLAN versorgt werden, hängen weiterhin vom Netz dazwischen ab. Ist das
  wichtig, dokumentiere es mit einer Abhängigkeit.
- **Netzgrenzen (Tag):** Firewall-Regeln stehen nicht in NetBox, der Tag muss deshalb von Hand gesetzt werden. Markiere jedes
  Interface, das in das getrennte Netz führt, bei einem Hochverfügbarkeits-Paar an beiden Geräten: Ein paralleles Kabel ohne
  Tag verbindet die beiden Geräte weiterhin. Braucht das getrennte Netz das Gerät für etwas anderes (z. B. Internetzugang),
  dokumentiere das mit einer Abhängigkeit.
- **VPN-Tunnel:** Nur Tunnel, die an Geräte-Interfaces enden, zählen, nicht die von virtuellen Maschinen. Leitungen werden
  einem Tunnel nur zugeordnet, wenn sie am VPN-Router selbst (oder dessen Virtual Chassis) angeschlossen sind, nicht an einer
  Firewall davor. Ein Tunnel zwischen zwei Netzen mit jeweils eigenem Core-Gerät wird nicht verfolgt. Isoliert heißt „kein Weg
  zum Core“: Das lokale Netz einer Außenstelle kann weiterlaufen.
- **Leitungen mit zwei dokumentierten Enden** zählen als direkte Verbindung der beiden Geräte; ein Ausfall der Leitung
  selbst unterbricht diesen Weg nicht.
- **Strom:** Ein Gerät gilt als versorgt, solange ein Netzteil Strom hat. Geräte, die mehrere benötigen, sind nicht
  abgebildet.
- **Konservativ:** Verliert ein Cluster das Quorum, gelten alle seine VMs als ausgefallen.
- **Keine Kapazitätsprüfung:** Ob die verbleibenden Hosts genug Ressourcen haben, wird nicht geprüft.
- **Ceph** wird nicht eigens modelliert; ein Storage-Netz bildest du über Redundanzgruppen und Abhängigkeiten ab.
- **Bei HA-VMs ist der aktuelle Host bewusst nicht dokumentiert** – bei einem Hostausfall gibt die Analyse einen
  Hinweis pro Cluster aus.
- **Die Ergebnisse sind nur so gut wie die Daten:** Fehlende Verkabelung, Netzteile oder Abhängigkeiten führen dazu,
  dass Auswirkungen nicht gemeldet werden.

## Entwicklung

```bash
cd ~/dev/netbox/netbox-docker   # oder die eigene NetBox
python manage.py test netbox_dependencies --keepdb
```

Die Rechenkerne für Impact und Baum (`engine.py`) sind reine Funktionen; ihre Szenario-Tests brauchen keine Datenbank.

## Lizenz

[Apache License 2.0](LICENSE), dieselbe Lizenz wie NetBox.
