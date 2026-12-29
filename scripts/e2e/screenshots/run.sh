#!/usr/bin/env bash
# run.sh – Produktbilder fuer README, Doku und Website erzeugen (docs/screenshots/*.webp).
#
# Ablauf: Image aus diesem Checkout bauen -> je Sprache eine frische Umgebung starten (compose.shots.yaml: MariaDB,
# drei PowerDNS 5.1, Backend) -> Beispielfirma anlegen (seed.js) -> Bilder aufnehmen (shoot.js) -> Abbau.
# Laeuft neben Produktion und E2E-Lauf: eigener Projektname, eigenes internes Netz, kein Host-Port.
#
# Aufruf (aus beliebigem Verzeichnis), alle 18 Bilder neu:
#   scripts/e2e/screenshots/run.sh
#
#   --lang de|en    nur diese Sprache
#   --only LISTE    nur diese Bilder (Komma-getrennt, z. B. zones,dnssec)
#   --out DIR       Zielordner (Default docs/screenshots)
#   --no-build      vorhandenes Image pdnsmgr-shots:local verwenden
#   --keep          Umgebung stehen lassen (nur mit --lang); danach beliebig oft:
#   --reuse         gegen die stehende Umgebung aufnehmen, ohne Start und Seed
#   --down          nur abbauen und beenden
#
# Umgebung: SHOTS_IMAGE (Default pdnsmgr-shots:local), SHOTS_WORKDIR (Arbeitsordner, Default mktemp).
# Exit-Code: 0 = alle Bilder geschrieben, 1 = Fehler, 2 = Aufruffehler.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PROJECT="pdnsmgr-shots"
WITH_SLOT="$ROOT/scripts/dev/with-slot.sh"
STATE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/pdnsmgr-shots"

LANGS=(de en) ONLY="" OUT="$ROOT/docs/screenshots" BUILD=1 KEEP=0 REUSE=0 DOWN_ONLY=0
ARGS=("$@")
usage() { echo "$1" >&2; exit 2; }
while [ "$#" -gt 0 ]; do
  case "$1" in
    --lang) shift; LANGS=("${1:-}") ;;
    --only) shift; ONLY="${1:-}"; [ -n "$ONLY" ] || usage "--only braucht eine Liste" ;;
    --out) shift; OUT="${1:-}"; [ -n "$OUT" ] || usage "--out braucht einen Ordner" ;;
    --no-build) BUILD=0 ;;
    --keep) KEEP=1 ;;
    --reuse) REUSE=1; KEEP=1; BUILD=0 ;;
    --down) DOWN_ONLY=1 ;;
    -h|--help) sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) usage "Unbekanntes Argument: $1" ;;
  esac
  shift
done
for l in "${LANGS[@]}"; do case "$l" in de|en) ;; *) usage "--lang: de oder en" ;; esac; done
if [ "$KEEP" -eq 1 ] && [ "${#LANGS[@]}" -ne 1 ]; then usage "--keep/--reuse nur zusammen mit --lang de|en"; fi

log() { printf '[shots %s] %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
die() { log "FEHLER: $*"; exit 1; }
for tool in docker flock python3; do command -v "$tool" >/dev/null || die "$tool fehlt"; done
docker compose version >/dev/null 2>&1 || die "docker compose (v2) fehlt"

# Ein Lauf je Host, der ganze Lauf in einem Kapazitaets-Slot
if [ -z "${SHOTS_LOCK_HELD:-}" ]; then
  mkdir -p "${PDNSMGR_SLOT_DIR:-/tmp/pdnsmgr-slots}"
  exec {LOCK_FD}>>"${PDNSMGR_SLOT_DIR:-/tmp/pdnsmgr-slots}/shots.lock"
  flock -n "$LOCK_FD" || die "ein anderer Lauf ist aktiv"
  export SHOTS_LOCK_HELD=1
fi
if [ -z "${PDNSMGR_SLOT:-}" ]; then exec "$WITH_SLOT" bash "$0" "${ARGS[@]}"; fi

# Zufaellige Zugangsdaten je Umgebung; nur fuer --reuse im Cache-Ordner (Modus 0600), Abbau loescht sie.
secret() { python3 -c 'import secrets; print(secrets.token_urlsafe(24))'; }
if [ "$REUSE" -eq 1 ]; then
  [ -r "$STATE_DIR/env" ] || die "keine stehende Umgebung (zuerst --keep)"
  # shellcheck disable=SC1091
  . "$STATE_DIR/env"
else
  SHOTS_DB_PASSWORD="$(secret)" SHOTS_PDNS_KEY="$(secret)" SHOTS_JWT_SECRET="$(secret)" SHOTS_ADMIN_PASSWORD="Aa1-$(secret)"
fi
export SHOTS_DB_PASSWORD SHOTS_PDNS_KEY SHOTS_JWT_SECRET SHOTS_ADMIN_PASSWORD
export SHOTS_IMAGE="${SHOTS_IMAGE:-pdnsmgr-shots:local}"
SHOTS_UID="$(id -u)" SHOTS_GID="$(id -g)"
PW_VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["devDependencies"]["@playwright/test"])' "$HERE/../ui/package.json")"
SHOTS_UI_IMAGE="mcr.microsoft.com/playwright:v${PW_VERSION}-noble"
export SHOTS_UID SHOTS_GID SHOTS_UI_IMAGE
OWN_WORK=0
[ -n "${SHOTS_WORKDIR:-}" ] || { SHOTS_WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/pdnsmgr-shots.XXXXXX")"; OWN_WORK=1; }
WORK="$(cd "$(mkdir -p "$SHOTS_WORKDIR" && echo "$SHOTS_WORKDIR")" && pwd)"
mkdir -p "$WORK/out" "$WORK/home"
chmod 700 "$WORK"
export SHOTS_WORKDIR="$WORK"

compose() { docker compose -p "$PROJECT" -f "$HERE/compose.shots.yaml" "$@"; }
down() {
  compose --profile tools down -v --remove-orphans --timeout 5 >/dev/null 2>&1 || log "Abbau unvollstaendig, siehe docker ps -a --filter name=$PROJECT"
  rm -f "$STATE_DIR/env"
}

if [ "$DOWN_ONLY" -eq 1 ]; then down; [ "$OWN_WORK" -eq 0 ] || rm -rf "$WORK"; log "abgebaut"; exit 0; fi

STATUS=1
finish() {
  if [ "$STATUS" -ne 0 ]; then
    docker logs pdnsmgr-shots-api >"$WORK/backend.log" 2>&1 || true
    log "Arbeitsordner (Log, Rohbilder): $WORK"
  fi
  if [ "$KEEP" -eq 1 ]; then log "Umgebung bleibt stehen, Abbau: scripts/e2e/screenshots/run.sh --down"; else down; fi
  if [ "$STATUS" -eq 0 ] && [ "$OWN_WORK" -eq 1 ]; then rm -rf "$WORK"; fi
  exit "$STATUS"
}
trap finish EXIT
trap 'exit 130' INT TERM

if [ "$BUILD" -eq 1 ]; then
  log "baue $SHOTS_IMAGE aus $ROOT ..."
  docker build --pull=false -q -t "$SHOTS_IMAGE" -f "$ROOT/backend/Dockerfile" "$ROOT" >/dev/null || die "docker build fehlgeschlagen"
fi
docker image inspect "$SHOTS_IMAGE" >/dev/null 2>&1 || die "Image $SHOTS_IMAGE fehlt (ohne --no-build starten)"

# Playwright und Helfer der UI-Tests (gleiches Lockfile). Nur dieser Schritt braucht Internet bzw. den npm-Cache.
prepare() {
  local cache="${E2E_UI_NPM_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/pdnsmgr-e2e-ui-npm}"
  mkdir -p "$cache" "$STATE_DIR"
  cp "$HERE/../ui/package.json" "$HERE/../ui/package-lock.json" "$WORK/"
  docker run --rm -u "$SHOTS_UID:$SHOTS_GID" -w /work -e HOME=/work/home -e npm_config_cache=/npm-cache \
    -e npm_config_update_notifier=false -v "$WORK:/work" -v "$cache:/npm-cache" --entrypoint npm "$SHOTS_UI_IMAGE" \
    ci --no-audit --no-fund --prefer-offline --loglevel=error >/dev/null || die "npm ci fehlgeschlagen"
}
copy_sources() {
  rm -rf "$WORK/screenshots" "$WORK/ui"
  mkdir -p "$WORK/screenshots" "$WORK/ui"
  cp "$HERE"/*.js "$WORK/screenshots/"
  cp -r "$HERE/../ui/fixtures" "$WORK/ui/"
}
node_run() { compose --profile tools run --rm -T --no-deps -e SHOTS_ONLY="$ONLY" shots "$@"; }

[ -d "$WORK/node_modules" ] || prepare
copy_sources
rm -f "$WORK"/out/*
T0=$(date +%s)
for lang in "${LANGS[@]}"; do
  export SHOTS_LANG="$lang"
  if [ "$REUSE" -eq 0 ]; then
    down
    log "$lang: starte Umgebung"
    compose up -d --wait --wait-timeout 240 --quiet-pull db ns1 ns2 ns3 backend resolvers >/dev/null 2>"$WORK/up.log" \
      || { tail -n 20 "$WORK/up.log" >&2; die "Start fehlgeschlagen"; }
    log "$lang: lege Beispieldaten an"
    node_run seed.js
    if [ "$KEEP" -eq 1 ]; then
      (umask 077; for v in SHOTS_DB_PASSWORD SHOTS_PDNS_KEY SHOTS_JWT_SECRET SHOTS_ADMIN_PASSWORD; do
        printf '%s=%q\n' "$v" "${!v}"; done >"$STATE_DIR/env")
    fi
  fi
  log "$lang: nehme Bilder auf"
  node_run shoot.js
done

mkdir -p "$OUT"
cp "$WORK"/out/*.webp "$OUT/"
STATUS=0
log "fertig in $(( $(date +%s) - T0 )) s: $(find "$WORK/out" -name '*.webp' | wc -l) Bilder in $OUT"
