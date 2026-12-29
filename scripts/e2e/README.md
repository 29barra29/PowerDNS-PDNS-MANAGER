# E2E-Tests (`scripts/e2e/`)

End-to-End-Tests von PDNS Manager gegen echte Dienste: MariaDB 11, zwei PowerDNS-Server
(Default 5.1, waehlbar 4.9/5.0/5.1; API + LUA-Records) und einen Webhook-Empfaenger. Alles laeuft isoliert im
Compose-Projekt `pdnsmgr-e2e` und beruehrt eine parallel laufende Produktion nicht.

| Datei | Zweck |
|---|---|
| `run-e2e.sh` | Neuinstallation: Image bauen, Umgebung starten, `check_fresh(ctx)` aller Check-Module, Abbau |
| `upgrade-241-to-30.sh` | Upgrade-Pfad: 2.4.1-Datenbank seeden, aktuellen Stand starten, `check_upgrade(ctx)`, zweiter Start, `check_upgrade_restart(ctx)`, Abbau |
| `static-checks.sh` | statische Regeln des Bauplans (grep/AST, ohne Container) |
| `i18n_check.py` | Regeln `scripts-i18n` und `docs-i18n` (von `static-checks.sh` aufgerufen) |
| `installer-test.sh`, `installer/` | Test von `install.sh`, `setup.sh`, `update.sh` auf Deutsch und Englisch, ohne echtes Docker, siehe [Installationsskripte](#installationsskripte) |
| `compose.e2e.yaml` | Dienste `db`, `pdns1`, `pdns2`, `receiver`, `backend` (+ Werkzeug-Dienst `tools`) |
| `lib.sh` | gemeinsame Shell-Funktionen der beiden Lauf-Skripte |
| `seed_241.py` | erzeugt im Altstand-Image (Code und Pakete von 2.4.1) Schema und Altdaten fuer den Upgrade-Test |
| `webhook-receiver.py` | Webhook-Empfaenger (nur Standardbibliothek) |
| `pdns.conf` | gemeinsame PowerDNS-Einstellungen beider Testserver (nur Optionen, die alle Versionen kennen) |
| `pdns.d/` | versionsabhaengige PowerDNS-Einstellungen, siehe [PowerDNS-Versionen](#powerdns-versionen) |
| `checks/` | Check-Framework (`__init__.py`), Basis-Checks (`base.py`), Feature-Checks je Workstream, [ctx-API](checks/README.md) |
| `ui/` | UI-Smoke-Tests (Playwright/Chromium im Container gegen den E2E-Stack), Start ueber `run-e2e.sh --ui`; Details in [ui/README.md](ui/README.md) |
| `screenshots/` | Produktbilder fuer `docs/screenshots/` auf Deutsch und Englisch, eigenes Compose-Projekt, siehe [Produktbilder](#produktbilder) |

## Sicherheit: Produktion nicht beruehren

- Die `compose.yaml` im Repo-Wurzelverzeichnis hat feste Containernamen der Produktion
  (`dns-manager-api`, `dns-manager-db`). Sie wird von diesen Skripten **nie** verwendet – auch nicht in
  Kopien oder Worktrees. Die Skripte rufen ausschliesslich
  `docker compose -p pdnsmgr-e2e -f scripts/e2e/compose.e2e.yaml …` auf.
- Vor jedem Start prueft `lib.sh` die aufgeloeste Konfiguration: alle Container heissen
  `pdnsmgr-e2e-*`, einziges Netz `pdnsmgr-e2e-net`, Host-Ports nur auf `127.0.0.1` und nur zufaellig
  vergeben (das Backend zur Fehlersuche, Port per `docker compose -p pdnsmgr-e2e -f scripts/e2e/compose.e2e.yaml port backend 8000`).
- Es gibt keine `.env`: Zugangsdaten der Testdienste sind feste Testwerte im internen Netz, JWT-Secret
  und Admin-Passwort erzeugt jeder Lauf neu.
- Ein E2E-Lauf je Host (flock `/tmp/pdnsmgr-slots/e2e.lock`); der ganze Lauf belegt einen
  Kapazitaets-Slot (`scripts/dev/with-slot.sh`, siehe `scripts/dev/README.md`).
- Abbau mit `down -v`: Container, Netz und Volumes des Projekts werden entfernt, Images bleiben.

## Benutzung

Aus der Wurzel des Checkouts (Worktree):

```bash
scripts/e2e/run-e2e.sh                     # baut pdnsmgr-e2e:local, Neuinstallation, alle check_fresh
scripts/e2e/upgrade-241-to-30.sh --no-build # nutzt das Image, Upgrade v2.4.1 -> aktueller Stand (baut bei Bedarf das 2.4.1-Image)
scripts/e2e/upgrade-241-to-30.sh --no-build --with-downgrade # zusaetzlich Downgrade auf 2.4.1 und Re-Upgrade
scripts/e2e/run-e2e.sh --no-build --ui     # Neuinstallation + UI-Smoke-Tests (Playwright)
scripts/e2e/static-checks.sh               # statische Regeln (vor Wellenende 0b: --legacy-ok)
```

Optionen (beide Lauf-Skripte): `--no-build` (vorhandenes Image), `--keep` (Umgebung stehen lassen,
Abbau spaeter mit `scripts/e2e/run-e2e.sh --down`), `--only base,f5` (nur diese Check-Module).
`run-e2e.sh --list` zeigt die gefundenen Module. `run-e2e.sh --ui` fuehrt nach den API-Checks die
UI-Smoke-Tests aus, `--ui-only` nur diese (Playwright-Argumente per `E2E_UI_ARGS`, siehe `ui/README.md`). `upgrade-241-to-30.sh --ref <tag>` waehlt den
Altstand (Default `v2.4.1`, braucht die Git-Tags), `--rebuild-legacy` baut dessen Image neu.

Umgebung: `E2E_IMAGE` (Default `pdnsmgr-e2e:local`), `E2E_LEGACY_IMAGE` (nur Upgrade: fertiges Image des
Altstands statt des eigenen Builds `pdnsmgr-e2e-legacy:<ref>`), `E2E_WORKDIR` (Arbeitsordner, Default `mktemp`),
`E2E_WAIT_TIMEOUT` (Sekunden bis „healthy“, Default 240), `E2E_LOG_LEVEL` (Backend, Default `info`),
`E2E_PDNS_LOGLEVEL` (PowerDNS, Default 5), `E2E_PDNS_VERSION` und weitere (naechster Abschnitt).

Exit-Code 0 = alle Checks bestanden. Bei Fehlern bleibt der Arbeitsordner erhalten (Pfad steht am
Ende der Ausgabe) mit `backend-*.log`, `report-<modus>.json` und – beim Upgrade – `seed.json`
(Testgeheimnisse, Modus 0600).

Typische Laufzeiten auf dem Entwicklungs-Host (warmer Build-Cache): Image ~20 s, Neuinstallation ~35 s,
Upgrade ~40 s. Kalter Build 3–5 Minuten (npm ci + Frontend-Build im Dockerfile); das gilt beim ersten
Upgrade-Lauf auch fuer das Altstand-Image, danach wird es wiederverwendet.

## PowerDNS-Versionen

Beide Lauf-Skripte testen gegen `powerdns/pdns-auth-<version>:latest`:

| Variable | Werte | Bedeutung |
|---|---|---|
| `E2E_PDNS_VERSION` | `49`, `50`, `51` (Default `51`; auch `4.9` usw.) | Version beider Testserver |
| `E2E_PDNS1_VERSION`, `E2E_PDNS2_VERSION` | wie oben | abweichende Version fuer ns1 bzw. ns2, z. B. mitten in einem Upgrade |
| `E2E_PDNS_LUA_UPDATES` | `yes` (Default), `no` | nur 5.1: `enable-lua-record-updates`. `no` = Auslieferungszustand, PowerDNS lehnt LUA-Records per API ab |

```bash
scripts/e2e/run-e2e.sh --ui                                    # 5.1 mit UI-Smoke-Tests
E2E_PDNS_VERSION=49 scripts/e2e/run-e2e.sh --no-build          # 4.9
E2E_PDNS1_VERSION=49 scripts/e2e/run-e2e.sh --no-build         # gemischt: ns1 4.9, ns2 5.1
E2E_PDNS_LUA_UPDATES=no scripts/e2e/run-e2e.sh --no-build      # 5.1 im Auslieferungszustand
```

PowerDNS startet nicht, wenn eine Einstellung unbekannt ist. `pdns.conf` enthaelt deshalb nur Optionen, die alle
drei Versionen kennen; der Rest steht in `pdns.d/49.conf`, `50.conf`, `51.conf` bzw. `51-no-lua-updates.conf`
(Auswahl: `lib.sh`, `e2e_pdns_select`). Der Runner schreibt Version und LUA-Status beider Server an den Anfang der
Ausgabe und in `report-<modus>.json`. Images aktualisieren: `docker pull powerdns/pdns-auth-51:latest`.

Checks fragen die Version nicht aus der Umgebung ab, sondern den Server: `ctx.pdns.version("ns1")` und
`ctx.pdns.lua_updates("ns1")`, in den UI-Specs `pdns.luaUpdates('ns1')`. Unterschiede, die die Checks beruecksichtigen:

- **Serial bei Schluesselaenderungen** (`f4.py`): PowerDNS erhoeht ihn ab 5.0 selbst, bis 4.9 nur das Panel.
- **LUA-Records** (`f15.py`, `ui/tests/16-pending-wave3.spec.js`): Mit `E2E_PDNS_LUA_UPDATES=no` pruefen sie statt
  des Anlegens die Ablehnung. Die Meldung muss `enable-lua-record-updates` nennen.

## Installationsskripte

```bash
scripts/e2e/installer-test.sh                       # alle Faelle, Deutsch und Englisch (rund 20 s)
scripts/e2e/installer-test.sh --lang en --only setup_ --verbose
scripts/e2e/installer-test.sh --list
```

`installer/run.py` startet die Skripte in einem Pseudo-Terminal und beantwortet die Fragen wie von Hand (Antwort + Enter).
`docker`, `sudo`, `curl`, `ss`, `ip`, `id` und `sleep` kommen aus `installer/stubs/` und werden ueber `STUB_*`-Variablen
gesteuert; `git clone` holt ein oertliches Repo, das aus dem Arbeitsstand gebaut wird. Es laeuft also kein Container und
es wird kein Port geoeffnet. Ist Docker Compose installiert, liest zusaetzlich `docker compose config` (braucht keinen
Daemon) die erzeugte `.env` mit Sonderzeichen. Jeder Fall prueft nebenbei, dass die Ausgabe nur in der gewaehlten Sprache
erscheint. Neue Frage oder neuer Weg in einem der drei Skripte: hier einen Fall ergaenzen.

## Produktbilder

```bash
scripts/e2e/screenshots/run.sh                              # alle Bilder in beiden Sprachen neu (rund 2 Minuten + Build)
scripts/e2e/screenshots/run.sh --lang en --only history     # ein Bild
scripts/e2e/screenshots/run.sh --lang de --keep --out /tmp/bilder  # Umgebung stehen lassen, danach beliebig oft:
scripts/e2e/screenshots/run.sh --lang de --reuse --only zones --out /tmp/bilder
scripts/e2e/screenshots/run.sh --down                       # Abbau
```

Der Lauf baut das Image aus dem Checkout, startet je Sprache eine frische Umgebung, legt eine Beispielfirma an und
schreibt `docs/screenshots/<bild>.<sprache>.webp` (2160x1350 Pixel, hoechstens 250 KB). Nach Aenderungen an Oberflaeche,
Texten oder `VERSION` (steht in der Seitenleiste) neu aufnehmen und **jedes Bild ansehen**.

| Datei | Zweck |
|---|---|
| `run.sh` | Ablauf und Optionen (`--help`) |
| `compose.shots.yaml` | MariaDB, ns1/ns2 (schreibbar, eigene Datenbank), ns3 (Secondary, im Panel nur lesend), Backend |
| `data.js` | Namen, Zonen und Texte je Sprache; nur Dokumentationswerte (`example.*`, 192.0.2.0/24, 2001:db8::/32) |
| `seed.js` | legt die Daten ueber die Panel-API mit drei Konten an und datiert Protokoll und Serials zurueck |
| `shoot.js` | ein Eintrag in `SHOTS` je Bild; bricht ab bei Fehlermeldung, Ladeanzeige oder Fehler in der Browser-Konsole |
| `resolver.py` | Stellvertreter fuer die oeffentlichen Resolver |

- **Isolation:** Projekt `pdnsmgr-shots`, Container `pdnsmgr-shots-*`, kein Host-Port, Netz ohne Internet, eigener Lock
  neben dem E2E-Lauf, zufaellige Zugangsdaten je Lauf. Das Docker-Netz belegt waehrend des Laufs 192.0.2.0/24
  (Dokumentationsbereich, im Internet nicht vergeben).
- **Propagation:** Die drei Nameserver antworten wirklich unter den Adressen aus der Beispielzone. Die Zeilen 1.1.1.1,
  8.8.8.8 und 9.9.9.9 sind nachgestellt: `resolver.py` traegt diese Adressen nur im Netzwerk-Namensraum des Backends und
  reicht Antworten von ns1 weiter.
- **Neues Bild:** Eintrag in `SHOTS`, Selektoren ueber `t('…')` aus den Sprachdateien, neue Beispieltexte in `data.js` in
  beiden Sprachen.

## Ablauf im Detail

**Neuinstallation (`run-e2e.sh`)**: Image aus `backend/Dockerfile` bauen (Smoke `import app.main`) →
Reste frueherer Laeufe entfernen → alle Dienste starten und auf `healthy` warten (`PDNS_SERVERS`
traegt beide PowerDNS-Server ein, `INITIAL_ADMIN_PASSWORD` legt den Admin an) → Runner im Dienst
`tools` (gleiches Image, `scripts/e2e` read-only unter `/e2e`, Arbeitsordner unter `/state`):
Admin-Login, Admin-Panel-Token, Testbenutzer `e2e-user` mit eigenem Panel-Token → `check_fresh(ctx)`
aller Module (`base` zuerst, dann alphabetisch) → Abbau.

**Upgrade (`upgrade-241-to-30.sh`)**: Altstand-Image `pdnsmgr-e2e-legacy:<ref>` bereitstellen
(`git archive <ref>` als Build-Kontext mit dem `backend/Dockerfile` des Altstands, also Code **und**
Paketversionen von 2.4.1; ein vorhandenes Image desselben Commits – Label `pdnsmgr.e2e.legacy-commit` – wird
wiederverwendet) → `db`, `pdns1`, `pdns2`, `receiver` starten → `seed_241.py` im Dienst `tools` mit dem
Altstand-Image (`E2E_IMAGE` nur fuer diesen Aufruf umgestellt, `PYTHONPATH=/app`; 2.4.1-`init_db`, Hashes,
Datenformate und eine ueber den Zonen-Endpunkt von 2.4.1 angelegte Zone; Inhalt siehe Docstring) →
Backend des aktuellen Stands starten (erster Start migriert) → `check_upgrade(ctx)` →
`docker compose restart backend` → `check_upgrade_restart(ctx)` (Module ohne diese Funktion werden
uebersprungen) → Abbau. Das aktuelle Image eignet sich nicht fuer den Altstand: ab 3.0.1 fehlt dort z. B.
`python-jose`, das der 2.4.1-Code importiert. `--with-downgrade` prueft zusaetzlich den Weg
`prepare-downgrade` -> 2.4.1 (Dienst `backend` mit dem Altstand-Image, Container `pdnsmgr-e2e-legacy`) ->
erneuter Start des aktuellen Stands (Bauplan A.8, `checks/f5.py`).

## Webhook-Empfaenger

Im E2E-Netz unter `http://receiver:8080`. Webhook-Ziele: `ctx.receiver.url("name", fail=2)` →
`http://receiver:8080/hook/name?fail=2`. Query-Parameter: `status=<code>` (feste Antwort), `fail=N`
(erste N Versuche je Zustellung mit 500), `delay=S` (Antwort verzoegern, max. 60 s).
`GET /deliveries[?path=/hook/name]` liefert alle Zustellungen mit Headern und exaktem Rohkoerper
(`body_b64`, fuer HMAC-Pruefungen); `DELETE /deliveries` leert den Speicher.

## Neue Checks (Feature-Workstreams)

Jeder Workstream mit neuer API liefert **eine eigene Datei** `scripts/e2e/checks/<ws>.py`
(z. B. `f6.py`, `f9f11.py`) mit `check_fresh(ctx)` und/oder `check_upgrade(ctx)`
(optional `check_upgrade_restart(ctx)`). Die Skripte finden sie automatisch; `base.py`,
`__init__.py` und die Skripte werden dafuer nicht geaendert. API und Konventionen:
[checks/README.md](checks/README.md).

## Statische Regeln (`static-checks.sh`)

| Regel | ab | prueft |
|---|---|---|
| `shell-syntax` | sofort | `bash -n` aller `*.sh` (+ `shellcheck -S error`, falls installiert) |
| `scripts-i18n` | sofort | `install.sh`, `setup.sh`, `update.sh`: gleicher Sprachblock, jeder Text deutsch und englisch mit denselben Variablen, kein `read -n`; certbot-Hook nur englisch |
| `docs-i18n` | sofort | `*.en.md`: gleiche Gliederung, Befehle und Tabellen wie die deutsche Datei, keine toten Links und Anker; ohne `*.en.md` SKIP. Ausnahmen: `<!-- i18n-skip-start -->` bis `<!-- i18n-skip-end -->`, `<!-- i18n-ok -->` je Zeile |
| `e2e-checks` | sofort | Check-Module kompilieren und definieren eine `check_*`-Funktion |
| `webhook-legacy` | 0b | kein `deliver_webhooks_background` in `backend/app` |
| `role-admin` | 0b | kein Inline-`x.role == "admin"` ausserhalb `core/auth.py` (Ausnahme: Kommentar `static-ok: role-admin`) |
| `audit-raw` | 0b | kein rohes `AuditLog(` ausserhalb `services/audit.py` |
| `router-order` | 0b | jedes Router-Modul hat `ROUTER_ORDER` oder einen `LEGACY_ROUTER_ORDER`-Eintrag, keine Dopplungen |
| `route-policy` | 0b | `tests/route_policy/` + `tests/test_route_policy.py` vorhanden (Vollstaendigkeit: pytest) |
| `dbwrite-test` | 0b | `tests/test_db_dependency_scope.py` vorhanden (Pruefung: pytest) |
| `locales-json` | sofort | `frontend/src/locales/<lang>.json` nur in Commits mit Betreff `locales:` geaendert (seit `--base`, Default merge-base mit `main`); eine neue Sprachdatei ist erlaubt |
| `fragments-empty` | `--wave-end` | keine Locale-Fragmente mehr nach dem Merge |

Vor dem Ende von Welle 0b sind die 0b-Regeln auf dem 2.4.1-Stand erwartungsgemaess rot; mit
`--legacy-ok` melden sie WARN statt FAIL.
