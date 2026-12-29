#!/usr/bin/env bash
# installer-test.sh – Test von install.sh, setup.sh und update.sh auf Deutsch und Englisch, ohne echtes Docker.
#
# Die Skripte laufen in einem Pseudo-Terminal (scripts/e2e/installer/run.py), Antworten kommen wie von Hand
# ("x" + Enter). docker, sudo, curl, ss, ip, id und sleep sind Attrappen (scripts/e2e/installer/stubs), git klont
# aus einem oertlichen Repo, das aus dem Arbeitsstand gebaut wird. Es entsteht nichts ausserhalb eines
# temporaeren Ordners, es wird kein Port geoeffnet und kein Container angefasst.
#
# Aufruf (aus beliebigem Verzeichnis):
#   scripts/e2e/installer-test.sh [--lang de|en] [--only teilname] [--list] [--verbose] [--keep]
#
#   --lang de|en   nur diese Sprache (Default: beide)
#   --only TEXT    nur Faelle, deren Name TEXT enthaelt
#   --list         Faelle auflisten
#   --verbose      Mitschrift jedes Falls ausgeben (sonst nur bei Fehlern)
#   --keep         temporaeren Ordner behalten
#
# Exit-Code: 0 = alle Faelle ok, 1 = mindestens ein Fehler, 2 = Aufruffehler oder fehlendes Werkzeug.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for tool in python3 git openssl awk; do
  command -v "$tool" >/dev/null || { echo "$tool fehlt" >&2; exit 2; }
done
exec python3 -I "$DIR/installer/run.py" "$@"
