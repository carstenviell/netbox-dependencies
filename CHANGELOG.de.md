[English](CHANGELOG.md) | **Deutsch**

# Changelog

Format angelehnt an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionen nach [SemVer](https://semver.org/lang/de/).
Bis 1.x: Schema-Versionen je Custom Object Type nach PEP 440, Git-Tag `schema-<version>`.

## [2.5.1] – 2026-12-11
### Behoben
- Deutsche Übersetzung: Das Feld *Mindestens aktiv* auf der Seite einer Redundanzgruppe erschien auf Englisch.

## [2.5.0] – 2026-12-04
### Neu
- Einstellung **Tag für Netzgrenzen**: Interfaces mit dem ausgewählten Tag trennen zwei Core- oder weiterleitende Geräte, z. B. der DMZ-Port eines VPN-Routers, dessen Firewall den Verkehr zum Core sperrt. Bisher galt der Router immer als Ersatzweg, ein Ausfall des echten Wegs zur DMZ wurde deshalb nicht gemeldet. Ohne ausgewählten Tag ändert sich nichts. `migrate` ist nötig.

### Geändert
- Tab *Abhängigkeiten* und Befunde sprechen jetzt von *Netzgrenze* statt *Access-Port*, weil sowohl Access-Ports als auch der Tag der Grund sein können.

## [2.4.0] – 2026-12-04
### Neu
- **VPN-Tunnel** zählen als Netzverbindung: Ein aktiver Tunnel, der zwischen zwei Geräte-Interfaces dokumentiert ist, verbindet diese wie ein Kabel (Hub und Spoke: nur Hub ↔ Spoke). Fällt ein VPN-Router aus oder wird er gewartet, wird die Außenstelle dahinter gemeldet. Impact-Analyse, Redundanzprüfung, Abhängigkeitsbaum und Tab *Abhängigkeiten* berücksichtigen das.
- Ein Tunnel fällt aus, wenn alle an einem Ende dokumentierten Leitungen ausgefallen sind. Die Redundanzprüfung führt eine solche Leitung als einzelnen Ausfallpunkt auf.
- Ein Tunnel zwischen zwei Netzen mit jeweils eigenem Core-Gerät wird nicht verfolgt.

### Behoben
- Leitungen, deren andere Seite als Provider-Netzwerk oder Standort dokumentiert ist, werden jetzt als Gegenstelle des verkabelten Geräts erkannt. Bisher galt das nur für Leitungen ohne dokumentierte andere Seite.

## [2.3.0] – 2026-12-04
### Neu
- Einstellung **Access-Ports zwischen Switches**: Kabel zwischen zwei Core- oder weiterleitenden Geräten, deren Ports im 802.1Q-Modus *Untagged* (Access) stehen, können als Netzgrenze gelten (beide Enden, mindestens ein Ende oder immer verfolgen). Bei LAG-Mitgliedern zählt der Modus des LAG.
- Tab *Abhängigkeiten* an Geräten: Switches, die wegen einer solchen Grenze nicht verfolgt werden. Redundanzprüfung und Impact-Analyse: eigener Befund für weiterleitende Geräte, die nur über Access-Ports angebunden sind.

### Geändert
- Zwei Switches, die an **beiden** Enden über Access-Ports verbunden sind, gelten jetzt standardmäßig als getrennte Netze: Das andere Netz wird nicht mehr als betroffen gemeldet, und sein Core zählt nicht mehr als Ersatzweg. *Immer verfolgen* stellt das Verhalten von 2.2.0 wieder her. `migrate` ist nötig.

## [2.2.0] – 2026-12-04
### Neu
- **Netzwerk-Abhängigkeiten werden live abgeleitet**, aus Verkabelung und Virtual Chassis: Ein Gerät fällt aus, wenn es keinen Kabelweg zu einem Core-Gerät mehr hat. Redundanzgruppen und Abhängigkeiten für Switch-Netze sind nicht mehr nötig. Core- und weiterleitende Geräte werden über die Geräterolle ausgewählt.
- **Einstellungsseite** (*Abhängigkeiten → Einstellungen*, Superuser): Core-Rollen, weiterleitende Rollen, Stack-Wartung (einzeln oder ganzer Stack, mit Ausnahmen), Teilausfälle, Vorbelegung für QDevice-Stimmen und Tag für VMs ohne HA.
- **Redundanzprüfung** mit CSV-Export: einzelne Ausfallpunkte bei Strom und Netzwerk, Geräte mit mehreren Netzteilen an einer gemeinsamen Quelle, mit nur einem oder mit undokumentierten Netzteilen, weiterleitende Geräte ohne Weg zum Core.
- Tab *Abhängigkeiten* an Geräten: Uplinks, Stromquellen und einzelne Ausfallpunkte. Abhängigkeitsbaum: Uplinks.

### Geändert
- Impact-Analyse: Ein Gerät, das einen von mehreren Uplinks oder eines von mehreren Netzteilen verliert, wird jetzt als *degradiert* gemeldet, harte Abhängigkeiten geben das weiter. In den Einstellungen abschaltbar.
- Verkabelung und Strom werden mit einer festen Zahl von Abfragen gelesen statt mit mehreren je Interface.

### Behoben
- Waren zwei Switches miteinander oder mit einem noch laufenden gemeinsamen Nachbarn verbunden, wurden Geräte hinter einem ausgefallenen Core nicht als isoliert gemeldet.

## [2.1.0] – 2026-12-04
### Geändert
- Detailseiten: Der Bereich *Abhängigkeiten* steht nicht mehr unter der Rack-Ansicht, sondern als kompakte Karte in der linken Spalte (Anzahl, Impact-Analyse, Link zu den Details). Die vollständigen Listen stehen im neuen Tab *Abhängigkeiten* (Recht `view_dependency`).

### Behoben
- Die Detailseiten von *Abhängigkeiten* und *Mitgliedern von Redundanzgruppen* brachen mit `TemplateDoesNotExist` ab, dadurch erschien nach *Erstellen* eine Fehlerseite (das Objekt selbst war gespeichert). Regressionstests rufen jetzt die Seiten aller Modelle auf und legen Abhängigkeiten über das Formular an.

## [2.0.1] – 2026-11-22
### Sicherheit
- Impact-Analyse: Begründungen und Migrationshinweise (Seite und CSV-Export) nannten die auslösenden Objekte, auch wenn der Benutzer sie nicht sehen darf (z. B. eine Redundanzgruppe hinter einer sichtbaren Applikation). Namen verborgener Objekte erscheinen jetzt als „(verborgenes Objekt)“. Gefunden im zweiten Security-Review; Regressionstest `test_reasons_mask_hidden_objects`.

## Offen

### Roadmap
1. Daten vervollständigen: Hosts mit Cluster-Zuordnung, Verkabelung, Strom (Unterverteilung → Stromkreis → Netzteil).
2. Pilotprozess vollständig modellieren.
3. **Hypervisor-Sync** (z. B. Proxmox) mit Zeitplan: nie destruktiv, Abweichungen nur melden; HA-Status übernehmen, `device` nur bei VMs ohne HA setzen.
4. **Backup-Abgleich:** Applikation mit RPO → VMs → Backup-Jobs; fehlende oder zu seltene Sicherungen als Befund.

Datenbefunde werden **nicht** im Repository geführt (sicherheitsrelevant).

---

## [2.0.0] – 2026-11-22
Aus dem Abhängigkeitsmodell wird das **NetBox-Plugin netbox-dependencies** (Repository umbenannt von netbox-abhaengigkeiten; alte Links leiten weiter).

### Neu
- Eigene Modelle Geschäftsprozess, Applikation, Redundanzgruppe (mit Mitgliedern), Abhängigkeit – mit Liste, Detail, Bearbeiten, Massenimport/-löschung, REST-API und Suche. Die Prüfung RTO ≤ MTPD erfolgt jetzt direkt beim Speichern.
- Impact-Analyse und Abhängigkeitsbaum als Plugin-Seiten statt Custom Scripts, mit CSV-Export; Bereich „Abhängigkeiten“ auf den Detailseiten von Geräten, VMs, Clustern, Leitungen, Unterverteilungen, Stromkreisen und Diensten.
- Berechtigungen: Die Analyse rechnet auf der gesamten Infrastruktur, zeigt aber nur Objekte, die der Benutzer sehen darf (nur deren Anzahl).
- Mehrsprachigkeit: Oberfläche englisch mit mitgelieferter deutscher Übersetzung, Sprache nach Benutzer, sonst Englisch.
- Management-Command `import_custom_objects` übernimmt die Daten aus 1.x (Trockenlauf ohne `--commit`, idempotent). In der Testinstanz geprüft: alle 23 Objekte übernommen; die Impact-Analyse liefert in 7 Vergleichsszenarien exakt dieselben 65 Ergebnisse wie das bisherige Script.

### Geändert
- **Breaking:** Abhängigkeit vom Plugin NetBox Custom Objects entfällt; Auswahlwerte sind englisch (`runs_on`, `requires`, `authenticates_via`, `data_from`, `power_cooling`; `hard`, `degraded`, `none`).
- **Breaking:** Schnittstelle für andere Plugins: `/plugins/dependencies/impact/?scenario=outage|maintenance&device=…&virtualmachine=…` statt Script `ImpactAnalyse` mit `szenario`/`devices`/`vms`.
- Rechenkern unverändert übernommen (alle 15 Szenario-Tests), nur Bezeichner und Texte englisch und übersetzbar.

### Entfernt
- `impact_analyse.py` (Custom Scripts), `setup_abhaengigkeiten.py`, `abhaengigkeiten_schema.yaml`, `tests/test_engine.py` (Tests laufen jetzt im Plugin).

### Sicherheit
- Security-Audit vor dem Release (Bericht lokal): Der Bereich auf Detailseiten zeigt keine Gegenseiten ohne Leseberechtigung; die API verrät nicht, ob nicht sichtbare Objekt-IDs existieren; CSV-Export gegen Formel-Injection geschützt.

---

## [1.0.6] – 2026-11-22
### Dokumentation
- **README:** Anbindung an das Plugin `netbox-patch-management`. Der Script-Name `ImpactAnalyse` und die Felder `szenario`, `devices`, `vms` sind jetzt eine Schnittstelle und dürfen nicht umbenannt werden.

## [1.0.5] – 2026-11-21
### Neu
- **README:** Custom Links „Impact-Analyse“ für Gerät, VM, Cluster, Unterverteilung, Stromkreis und Leitung (`?devices=`, `?vms=`, `?clusters=`, `?powerpanels=`, `?powerfeeds=`, `?circuits=` mit `{{ object.pk }}`). Das Objekt ist im Formular vorausgewählt.
### Geändert
- Vorbefüllung des Script-Formulars aus GET-Parametern in NetBox 4.7 verifiziert. Damit ist auch der offene Punkt zu den Custom Links „Abhängigkeiten“ erledigt.

## [1.0.4] – 2026-11-16
### Behoben
- **Impact-Analyse / Abhängigkeitsbaum:** Einseitig terminierte Leitungen (z. B. Internetanschluss ohne dokumentierte Provider-Seite) werden als Gegenstelle erkannt. NetBox liefert bei solchen unvollständigen Kabelpfaden keine `connected_endpoints`. Bisher galt eine Firewall deshalb schon beim Ausfall ihres einzigen LAN-Switches als isoliert, und eine ausgefallene Leitung wirkte sich nicht auf das angeschlossene Gerät aus. Jetzt zählt die Leitungs-Terminierung am Pfadende (`CablePath.path_objects`, auch über Patchpanels hinweg).
- Tests: Szenario 15 (Gegenstellen).

## [1.0.3] – 2026-11-16
### Behoben
- **Impact-Analyse:** Betroffene Prozesse und Applikationen mit Stufe AUSFALL werden als Warnung statt als Fehler protokolliert. Bisher setzte NetBox den Job-Status dadurch auf „failed“, obwohl die Analyse korrekt durchlief. `log_failure` bleibt echten Fehlern vorbehalten (kein Ausgangsobjekt, Custom Object Types nicht ladbar, Objekt nicht gefunden). Die Stufe steht weiterhin im Text und in der CSV.

## [1.0.2] – 2026-11-16
### Behoben
- **Abhängigkeitsbaum:** Fehlen das Plugin oder die Custom Object Types `abhaengigkeit`/`redundanzgruppe`, bricht das Script mit einer verständlichen Meldung ab statt mit `KeyError`/`ImportError` (gleiches Verhalten wie die Impact-Analyse).
- **Tests:** Irreführende Zwischenausgabe „alle 9 Szenarien OK“ heißt jetzt „Szenarien 1–9 OK“.

## [1.0.1] – 2026-11-16
### Veröffentlichung
- **Hinzugefügt:** Veröffentlichung als öffentliches GitHub-Repository, Release `v1.0.1`.
- **Geändert:** `.gitignore` schließt zusätzlich `CLAUDE.md` und `.DS_Store` aus.
- **Entfernt:** Verweis auf `CLAUDE.md` im `README.md` (Datei ist nicht Teil des Repositorys).

## [1.0.0] – 2026-11-08
### Dokumentation
- **Hinzugefügt:** Lizenz Apache-2.0 (`LICENSE`, SPDX-Header in den Python-Dateien).
- **Hinzugefügt:** `README.md` für die Veröffentlichung. Interne Befunde und Umgebungsdetails ausgelagert nach `INTERN.md` (nicht versioniert).


### Schema 1.1.0 (`abhaengigkeit`)
- **Hinzugefügt:** `custom-objects/redundanzgruppe` als Quelltyp. Damit sind Gruppe-zu-Gruppe-Abhängigkeiten wie DIST → CORE möglich.
- Status: in der Testinstanz eingespielt. Damit ist bestätigt, dass das Plugin das Erweitern von `related_object_types` bei einem bestehenden polymorphen Feld zulässt.

### Impact-Analyse / Abhängigkeitsbaum (`impact_analyse.py`)
- **Hinzugefügt:** Script **Abhängigkeitsbaum**. Es zeigt mehrstufig „benötigt“ und „wird benötigt von“, dazu direkte Verkabelung. Wiederholungen werden markiert, Endpunkte ab vier Stück zu einer Sammelzeile zusammengefasst, Objekte mit Unterbaum stehen zuerst.
- **Geändert:** Die VM-Logik folgt jetzt der Konvention „Host eingetragen = gebunden, nur Cluster = HA“. Der Tag `kein-ha` dient nur noch der Plausibilitätsprüfung. Für HA-VMs gibt es Hinweise pro Cluster (Neustart oder Live-Migration) statt einer Einzelbewertung pro VM.
- **Hinzugefügt:** Parameter „QDevice-Stimmen je Cluster“. Die erste Logzeile zeigt die Ausgangsobjekte.
- **Geändert:** Die CSV-Ausgabe nutzt lesbare Typnamen statt interner Modellnamen.
- **Hinzugefügt:** Impact-Analyse mit Ausbreitung über Strom, Kabel, Cluster-Quorum, VMs, Redundanzgruppen und Abhängigkeitskanten. Dazu Prüfungen der Datenqualität und CSV-Export.
- Tests: 14 Szenarien in `tests/test_engine.py`.
- In der Testinstanz verifiziert: Laden der Custom Objects, polymorphe Felder, Select-Werte, Lesen der Gruppenmitglieder, Kritikalität „degradiert“, gebundene VM bei Hostausfall, Isolation über Kabel.

### Plattform
- **Geändert:** Testinstanz von NetBox 4.5.4 auf **4.7** gehoben. Grund: Plugin 1.0.0 bricht unter 4.5.4 in den Listenansichten ab (`_apply_prefetching`).

### Schema 1.0.0 (alle Typen)
- **Hinzugefügt:** Typen `geschaeftsprozess`, `applikation`, `redundanzgruppe`, `abhaengigkeit`. Choice Sets `abhaengigkeit_typ` und `kritikalitaet`.
- **Hinzugefügt:** Ziele der Abhängigkeit sind Applikation, Redundanzgruppe, Geschäftsprozess, VM, Cluster, Device, Stromkreis, Unterverteilung, Service und Leitung.
- **Entfernt** vor dem ersten Anwenden: `error_message` an Unique-Constraints, weil das Plugin es dort nicht zulässt.
- Getestet: Erneutes Ausführen ändert nichts (`has_changes: false`), die Eindeutigkeit (Quelle, Ziel, Typ) greift, der Löschschutz greift für Quelle und Ziel.

### Setup (`setup_abhaengigkeiten.py`)
- **Hinzugefügt:** Choice Sets anlegen oder prüfen (nie überschreiben), Vorschau, Anwenden nach Bestätigung mit `ja`, destruktive Änderungen werden abgelehnt.
- **Korrigiert:** Die Vorschau erwartet das Dokument direkt als Body, das Anwenden erwartet es verpackt in `{"schema": …}`.
