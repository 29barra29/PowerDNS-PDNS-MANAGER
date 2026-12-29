#!/usr/bin/env bash
# Traegt die Version aus der Datei VERSION in README und INSTALL (deutsch und englisch) ein: Badge
# "version-vX.Y.Z" und das Beispiel "git checkout vX.Y.Z". Noch nicht vorhandene Dateien werden uebersprungen.
# Nach dem Aendern von VERSION einmal ausfuehren, dann die Dateien committen.
set -euo pipefail
cd "$(dirname "$0")/.."
V=$(head -n 1 VERSION 2>/dev/null | tr -d '[:space:]') || true
if ! [[ "${V:-}" =~ ^[0-9]+(\.[0-9]+)*([-.][0-9A-Za-z.]+)?$ ]]; then
  echo "Fehler: VERSION fehlt oder enthaelt keine Version (gelesen: '${V:-}')." >&2
  exit 1
fi
for f in README.md README.en.md INSTALL.md INSTALL.en.md; do
  if [ ! -f "$f" ]; then
    echo "uebersprungen (fehlt): $f"
    continue
  fi
  # Nur vollstaendige Versionen (v1.2.3) ersetzen, "git checkout <tag>" und andere Beispiele bleiben stehen.
  sed -i.bak -E "s/version-v[0-9]+(\.[0-9]+)+/version-v$V/g; s/git checkout v[0-9]+(\.[0-9]+)+/git checkout v$V/g" "$f"
  if cmp -s "$f" "$f.bak"; then echo "unveraendert: $f"; else echo "auf v$V gesetzt: $f"; fi
  rm -f "$f.bak"
done
