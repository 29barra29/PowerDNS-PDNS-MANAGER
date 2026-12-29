#!/bin/bash
# PDNS Manager - Update (Deutsch/Englisch): Git-Stand aktualisieren, Backend-Image bauen, Container neu starten.
# PDNS Manager - update (German/English): update the Git checkout, build the backend image, restart the containers.
#
# Schalter und Beispiele: ./update.sh --help
#
# Die .env wird hier nur gelesen, nie geaendert. Beim Update auf ein neues Release laeuft dieses Skript in der
# ALTEN Fassung bis zum Ende weiter (git checkout ersetzt die Datei, bash liest die geoeffnete alte weiter), aber
# schon mit der NEUEN compose.yaml: deren Dienst- und Volume-Namen und Standardwerte muessen vertraeglich bleiben.
#
# Schluessel-Sicherung (ab 3.0): Liegt der Schluessel nicht in der .env (SECRET_ENCRYPTION_KEY), sondern
# im Daten-Volume (/app/data/.secret_key), legt das Skript nach dem Start EINE Kopie je Schluessel unter
# ${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}/<stack>-<fingerprint>.key ab (Ordner 0700, Datei 0600) –
# nie neben den DB-Dump und nie im Stack-Ordner. Dieses Verzeichnis getrennt sichern.
set -e

# In den Projektordner wechseln, egal von wo aufgerufen (sonst liefe git fetch in einem fremden Repo). Ausnahmen:
# COMPOSE_FILE ist gesetzt (der Stack ist ausdruecklich benannt), oder das Skript liegt als Kopie ausserhalb.
# Ordner-Symlinks bleiben unaufgeloest, und wer schon im Projektordner steht, bleibt dort: Docker Compose leitet den
# Projektnamen vom Ordnernamen ab, ein anderer Name hiesse andere (leere) Volumes und ein Konflikt der Container.
SELF="${BASH_SOURCE[0]}"
SELF_DIR="$(cd -- "$(dirname -- "$SELF")" && pwd)"
if [ -L "$SELF" ] && [ ! -f "$SELF_DIR/compose.yaml" ]; then   # Symlink auf das Skript selbst, z. B. in ~/bin
    SELF_DIR="$(cd -- "$(dirname -- "$(readlink -f -- "$SELF" 2>/dev/null || printf '%s' "$SELF")")" && pwd)"
fi
if [ -z "${COMPOSE_FILE:-}" ] && [ -f "$SELF_DIR/compose.yaml" ] && ! [ . -ef "$SELF_DIR" ]; then
    cd -- "$SELF_DIR"
fi

# >>> pdnsmgr-lang v1 >>>
# Dieser Block ist in install.sh, setup.sh und update.sh Zeichen fuer Zeichen gleich (static-checks.sh, Regel
# scripts-i18n). Beide Sprachen stehen immer nebeneinander: say "deutsch" "english".
UI_LANG=""
lang_code() { # de|en aus Kuerzel oder Locale; leer, wenn nichts bestimmt ist (leer, C, POSIX)
    case "$1" in
        [Dd][Ee]|[Dd][Ee][-_.@]*) echo de ;;
        ''|C|C.*|POSIX) ;;
        *) echo en ;;
    esac
}
t()   { if [ "$UI_LANG" = en ]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }
say() { printf '%s\n' "$(t "$1" "$2")"; }
# ask VAR "deutsch" "english" [standard] – liest immer die ganze Zeile: bei "read -n 1" bliebe das Enter liegen und
# beantwortete die naechste Frage. Endet die Eingabe (Aufruf ohne Terminal), gilt der Standard; gibt es keinen,
# bricht das Skript ab – ebenso nach 20 solchen Fragen (sonst Endlosschleife, wenn der Standard abgelehnt wird).
ASK_EOF=0
ask() {
    local __v=""
    if ! read -r -p "$(t "$2" "$3")" __v; then
        ASK_EOF=$((ASK_EOF + 1))
        if [ -z "$__v${4:-}" ] || [ "$ASK_EOF" -gt 20 ]; then
            echo; say "❌ Keine Eingabe mehr – abgebrochen." "❌ No more input – cancelled."; exit 1
        fi
    fi
    __v=${__v%$'\r'}
    printf -v "$1" '%s' "${__v:-${4:-}}"
}
# ask_yn "deutsch" "english" y|n – j/ja/y/yes und n/nein/no gelten in beiden Sprachen, Enter = Standard
ask_yn() {
    local __r __p
    if [ "$3" = y ]; then __p=$(t "$1 (J/n): " "$2 (Y/n): "); else __p=$(t "$1 (j/N): " "$2 (y/N): "); fi
    while :; do
        __r=""; read -r -p "$__p" __r || __r=${__r:-$3}
        case "${__r%$'\r'}" in
            '') [ "$3" = y ]; return ;;
            [JjYy]|[Jj][Aa]|[Yy][Ee][Ss]) return 0 ;;
            [Nn]|[Nn][Oo]|[Nn][Ee][Ii][Nn]) return 1 ;;
        esac
        say "   Bitte j oder n eingeben." "   Please enter y or n."
    done
}
ask_lang() { # fragt die Sprache ab; Vorgabe aus $1 bzw. der Locale (de oder unbestimmt = Deutsch)
    local __d=1 __l
    __l=$(lang_code "${1:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}}")
    [ "$__l" != en ] || __d=2
    printf '%s\n' "Sprache / Language:" "   [1] Deutsch" "   [2] English"
    while :; do
        ask __l "[1/2] [$__d]: " "[1/2] [$__d]: " "$__d"
        case "$__l" in
            1|[Dd]*) UI_LANG=de; return ;;
            2|[Ee]*) UI_LANG=en; return ;;
        esac
    done
}
# env_value KEY [datei] – Wert aus der .env wie bei Docker Compose: letzte Zeile gilt, ohne aeussere
# Anfuehrungszeichen und Kommentar. Nichts wird in die Shell-Umgebung geladen.
env_value() {
    local line v=""
    [ -r "${2:-.env}" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in "$1="*|"export $1="*) v=${line#*=} ;; esac
    done < "${2:-.env}"
    v=${v%$'\r'}
    case "$v" in
        \'*) v=${v#\'}; v=${v%%\'*} ;;
        \"*) v=${v#\"}; v=${v%%\"*} ;;
        *) v=${v%%[[:space:]]#*}; v=${v%"${v##*[![:space:]]}"} ;;
    esac
    printf '%s' "$v"
}
# <<< pdnsmgr-lang v1 <<<

usage() {
    say "PDNS Manager – Update: neuestes Release holen, Backend bauen, Container neu starten.

  ./update.sh [Schalter]

  --rebuild          Image immer ohne Cache bauen (sonst nur bei Versionswechsel)
  --no-backup        keine Frage nach einem Datenbank-Dump
  --skip-fetch       kein git fetch/checkout, nur neu bauen und starten
  --no-key-backup    keine Kopie des Schlüssels für gespeicherte Geheimnisse anlegen
  --backup-key-only  nur diesen Schlüssel des laufenden Backends sichern, kein Update
  --lang de|en       Sprache der Ausgabe (sonst DEFAULT_LANGUAGE aus der .env, sonst Deutsch)
  --help             diese Hilfe

Ablage der Schlüsselkopie: \${PDNSMGR_KEY_BACKUP_DIR:-\$HOME/.pdnsmgr-keys}

Beispiele:
  ./update.sh
  ./update.sh --no-backup --rebuild
  ./update.sh --backup-key-only" \
        "PDNS Manager – update: fetch the latest release, build the backend, restart the containers.

  ./update.sh [options]

  --rebuild          always build the image without the cache (otherwise only when the version changes)
  --no-backup        do not ask about a database dump
  --skip-fetch       no git fetch/checkout, only rebuild and restart
  --no-key-backup    do not store a copy of the key for the stored secrets
  --backup-key-only  only back up this key of the running backend, no update
  --lang de|en       output language (otherwise DEFAULT_LANGUAGE from .env, otherwise German)
  --help             this help

Location of the key copy: \${PDNSMGR_KEY_BACKUP_DIR:-\$HOME/.pdnsmgr-keys}

Examples:
  ./update.sh
  ./update.sh --no-backup --rebuild
  ./update.sh --backup-key-only"
}

# ----------------------------------------------------------------------------
# Args und Sprache: --lang > DEFAULT_LANGUAGE aus der .env > Deutsch (Standard des Panels). Nie nach der Locale:
# viele deutsche Server laufen mit en_US, deren Ausgabe wuerde ungefragt umschalten.
# ----------------------------------------------------------------------------
FORCE_REBUILD=false
SKIP_BACKUP=false
SKIP_FETCH=false
SKIP_KEY_BACKUP=false
KEY_BACKUP_ONLY=false
SHOW_HELP=false
UNKNOWN_OPT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --rebuild|--no-cache) FORCE_REBUILD=true ;;
        --no-backup)          SKIP_BACKUP=true ;;
        --skip-fetch)         SKIP_FETCH=true ;;
        --no-key-backup)      SKIP_KEY_BACKUP=true ;;
        --backup-key-only)    KEY_BACKUP_ONLY=true ;;
        --lang)
            case "${2:-}" in
                ''|-*) echo "--lang: de | en" >&2; exit 2 ;;
            esac
            UI_LANG=$(lang_code "$2"); shift ;;
        --lang=*)             UI_LANG=$(lang_code "${1#--lang=}") ;;
        --help|-h)            SHOW_HELP=true ;;
        *)                    UNKNOWN_OPT=${UNKNOWN_OPT:-$1} ;;
    esac
    shift
done
LANG_HINT=false
if [ -z "$UI_LANG" ]; then
    UI_LANG=$(lang_code "$(env_value DEFAULT_LANGUAGE)")
    [ -n "$UI_LANG" ] || { UI_LANG=de; LANG_HINT=true; }
fi
if [ -n "$UNKNOWN_OPT" ]; then
    { say "❌ Unbekannter Schalter: $UNKNOWN_OPT" "❌ Unknown option: $UNKNOWN_OPT"; echo; usage; } >&2
    exit 2
fi
if $SHOW_HELP; then usage; exit 0; fi

KEY_BACKUP_DIR="${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}"

# ----------------------------------------------------------------------------
# Docker-Befehle (mit sudo-Fallback wie install.sh)
# ----------------------------------------------------------------------------
detect_docker() {
    if ! docker ps &> /dev/null && sudo docker ps &> /dev/null 2>&1; then
        COMPOSE_CMD="sudo docker compose"
        DOCKER_CMD="sudo docker"
    else
        COMPOSE_CMD="docker compose"
        DOCKER_CMD="docker"
    fi
}

# ----------------------------------------------------------------------------
# Schluessel fuer gespeicherte Geheimnisse sichern (ab 3.0) [S7]
# ----------------------------------------------------------------------------
# Name des Stacks fuer den Dateinamen der Kopie (Compose-Projektname oder Ordnername).
stack_name() {
    local n="${COMPOSE_PROJECT_NAME:-$(basename "$PWD")}"
    n=$(printf '%s' "$n" | tr -c 'A-Za-z0-9._-' '_')
    printf '%s' "${n:-pdns-manager}"
}

# Liegt $1 im Stack-Ordner (aktuelles Verzeichnis)? Dann waere die Kopie Teil desselben Backups.
path_inside_stack() {
    local target here
    command -v realpath >/dev/null 2>&1 || return 1
    target=$(realpath -m "$1" 2>/dev/null) || return 1
    here=$(realpath -m "$PWD" 2>/dev/null) || return 1
    case "$target/" in
        "$here"/*) return 0 ;;
    esac
    return 1
}

# Wert aus der Ausgabe von "python -m app.cli.secrets key-info" (Zeilen name=wert).
key_info_value() {
    printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -1
}

# $1 = ask (interaktiv nachfragen, Default ja) | yes (ohne Rueckfrage).
# Kopiert den Schluessel des laufenden Backends nach $KEY_BACKUP_DIR/<stack>-<fingerprint>.key,
# nur wenn diese Datei noch fehlt. Gibt nie den Schluessel aus. Rueckgabe 1 bei Fehlern.
backup_secret_key() {
    local mode="$1" info src fp kfile explicit target tmp len
    KEY_BACKUP_FILE=""
    if [ -f .env ] && grep -qE '^(export[[:space:]]+)?SECRET_ENCRYPTION_KEY=["'\'']?[^"'\''[:space:]#]' .env; then
        say "🔑 Der Schlüssel für gespeicherte Geheimnisse steht in der .env (SECRET_ENCRYPTION_KEY).
   Keine Kopie nötig – die .env getrennt vom DB-Backup sichern." \
            "🔑 The key for the stored secrets is in .env (SECRET_ENCRYPTION_KEY).
   No copy needed – back up .env separately from the database dump."
        return 0
    fi
    if ! info=$($COMPOSE_CMD exec -T backend python -m app.cli.secrets key-info 2>/dev/null); then
        say "⚠️  Schlüssel-Info nicht abrufbar (läuft das Backend in Version 3.x?).
   Schlüssel bitte von Hand sichern, siehe INSTALL.md → Geheimnisse & Schlüssel." \
            "⚠️  Cannot read the key info (is the backend running version 3.x?).
   Please back up the key by hand, see INSTALL.en.md → Secrets & keys."
        return 1
    fi
    src=$(key_info_value "$info" source)
    fp=$(key_info_value "$info" fingerprint)
    kfile=$(key_info_value "$info" key_file)
    explicit=$(key_info_value "$info" key_file_explicit)
    case "$src" in
        env)
            say "🔑 Der Schlüssel kommt aus SECRET_ENCRYPTION_KEY (Fingerprint $fp) – dort getrennt vom DB-Backup sichern." \
                "🔑 The key comes from SECRET_ENCRYPTION_KEY (fingerprint $fp) – back it up there, separately from the database dump."
            return 0
            ;;
        file) ;;
        *)
            say "⚠️  Kein Schlüssel für gespeicherte Geheimnisse aktiv (Quelle: ${src:-?}).
   Bitte Einstellungen → Sicherheit und das Backend-Log prüfen." \
                "⚠️  No key for the stored secrets is active (source: ${src:-?}).
   Please check Settings → Security and the backend log."
            return 1
            ;;
    esac
    if [ "$explicit" = "1" ]; then
        say "🔑 Der Schlüssel kommt aus SECRET_ENCRYPTION_KEY_FILE=$kfile (Fingerprint $fp) – diese Datei selbst sichern." \
            "🔑 The key comes from SECRET_ENCRYPTION_KEY_FILE=$kfile (fingerprint $fp) – back up that file yourself."
        return 0
    fi
    if ! printf '%s' "$fp" | grep -qE '^[0-9a-f]{12}$'; then
        say "⚠️  Unerwartete Schlüssel-Info vom Backend – keine Kopie angelegt." \
            "⚠️  Unexpected key info from the backend – no copy created."
        return 1
    fi
    if path_inside_stack "$KEY_BACKUP_DIR"; then
        say "⚠️  $KEY_BACKUP_DIR liegt im Stack-Ordner – dort wird der Schlüssel NICHT abgelegt
   (er würde mit dem DB-Backup zusammen gesichert). PDNSMGR_KEY_BACKUP_DIR auf einen Ordner
   außerhalb setzen und ./update.sh --backup-key-only ausführen." \
            "⚠️  $KEY_BACKUP_DIR is inside the stack folder – the key is NOT stored there
   (it would end up in the same backup as the database dump). Set PDNSMGR_KEY_BACKUP_DIR to a folder
   outside and run ./update.sh --backup-key-only."
        return 1
    fi
    target="$KEY_BACKUP_DIR/$(stack_name)-$fp.key"
    if [ -f "$target" ]; then
        say "🔑 Schlüssel bereits gesichert: $target (Fingerprint $fp)" "🔑 Key already backed up: $target (fingerprint $fp)"
        KEY_BACKUP_FILE="$target"
        return 0
    fi
    if [ "$mode" = "ask" ] && [ -t 0 ]; then
        if ! ask_yn "🔑 Schlüssel für gespeicherte Geheimnisse jetzt nach $KEY_BACKUP_DIR sichern?" \
                    "🔑 Back up the key for the stored secrets to $KEY_BACKUP_DIR now?" y; then
            say "   Übersprungen. Später nachholen: ./update.sh --backup-key-only (Fingerprint $fp)" \
                "   Skipped. To do it later: ./update.sh --backup-key-only (fingerprint $fp)"
            return 0
        fi
    fi
    if ! { ( umask 077; mkdir -p "$KEY_BACKUP_DIR" ) && chmod 700 "$KEY_BACKUP_DIR"; }; then
        say "⚠️  $KEY_BACKUP_DIR kann nicht angelegt werden – keine Kopie." "⚠️  Cannot create $KEY_BACKUP_DIR – no copy."
        return 1
    fi
    tmp="$target.tmp.$$"
    if ( umask 077; $COMPOSE_CMD exec -T backend cat "$kfile" > "$tmp" ) 2>/dev/null; then
        len=$(tr -d '\r\n' < "$tmp" | wc -c | tr -d ' ')
        if [ "$len" != "44" ]; then
            rm -f "$tmp"
            say "⚠️  Die Schlüsseldatei im Backend sieht ungültig aus – keine Kopie angelegt." \
                "⚠️  The key file in the backend looks invalid – no copy created."
            return 1
        fi
        chmod 600 "$tmp" && mv -f "$tmp" "$target"
        KEY_BACKUP_FILE="$target"
        say "🔑 Schlüssel gesichert: $target (Fingerprint $fp, nur für dich lesbar).
   Diesen Ordner NICHT in das Backup-Set des Stack-Ordners aufnehmen, sondern getrennt sichern
   (z. B. Passwortmanager oder anderes Medium). Ohne Schlüssel sind die Geheimnisse aus einem
   DB-Backup nicht lesbar. Fingerprint vergleichen: Einstellungen → Sicherheit." \
            "🔑 Key saved: $target (fingerprint $fp, readable only by you).
   Do NOT include this folder in the backup of the stack folder, back it up separately
   (e.g. password manager or another medium). Without the key, the secrets in a database
   dump cannot be read. Compare the fingerprint: Settings → Security."
        return 0
    fi
    rm -f "$tmp"
    say "⚠️  Schlüssel konnte nicht aus dem Backend kopiert werden – bitte von Hand sichern (INSTALL.md)." \
        "⚠️  Could not copy the key from the backend – please back it up by hand (INSTALL.en.md)."
    return 1
}

if $KEY_BACKUP_ONLY; then
    detect_docker
    if backup_secret_key yes; then
        exit 0
    fi
    exit 1
fi

! $LANG_HINT || echo "English output: ./update.sh --lang en  (permanent: DEFAULT_LANGUAGE=en in .env, also the default language of the panel)"
say "🔄 Suche nach Updates…" "🔄 Looking for updates…"

if [ ! -e .git ]; then
    say "❌ Kein Git-Repository in diesem Ordner ($PWD).
   Das passiert z. B. nach reiner Tarball-Installation ohne git clone.
   Lösung: Projekt mit git klonen und .env + Datenbank übernehmen (INSTALL.md → Backup & Restore)." \
        "❌ This folder ($PWD) is not a Git repository.
   This happens e.g. after a tarball installation without git clone.
   Solution: clone the project with git and take over .env and the database (INSTALL.en.md → Backup & restore)."
    exit 1
fi

VERSION_BEFORE=$(cat VERSION 2>/dev/null | head -1 | tr -d '\r\n' || echo "?")

# ----------------------------------------------------------------------------
# Git: Tags + neueste Commits holen
# ----------------------------------------------------------------------------
GIT_BEFORE="" CURRENT_BRANCH=""
if ! $SKIP_FETCH; then
    # Lokale Aenderungen an versionierten Dateien (typisch: compose.yaml fuer die Port-Bindung
    # editiert) lassen git checkout/pull mit "would be overwritten" scheitern -> vorher klar sagen.
    if [ -n "$(git status --porcelain --untracked-files=no 2>/dev/null)" ]; then
        echo ""
        say "⚠️  Lokale Änderungen an versionierten Dateien gefunden:" "⚠️  Local changes to versioned files found:"
        git status --short --untracked-files=no 2>/dev/null | sed 's/^/     /'
        say "    Damit bricht das Update (git checkout/pull) gleich ab.
    Bitte compose.yaml nicht editieren – die Port-Bindung gehört als
    BIND_ADDR=127.0.0.1 / HOST_PORT=5380 in die .env.
    Änderungen beiseitelegen: git stash   (oder verwerfen: git checkout -- <datei>)" \
            "    The update (git checkout/pull) will fail because of them.
    Please do not edit compose.yaml – the port binding belongs into .env as
    BIND_ADDR=127.0.0.1 / HOST_PORT=5380.
    Put the changes aside: git stash   (or discard them: git checkout -- <file>)"
        echo ""
    fi

    # `--prune` raeumt entfernte Branches auf. Bewusst KEIN --prune-tags mehr,
    # weil das lokale Tags wischt, die nicht im Remote sind (User-eigene Marker).
    git fetch origin --tags --force --prune

    GIT_BEFORE=$(git rev-parse -q --verify HEAD 2>/dev/null || true)
    CURRENT_BRANCH=$(git symbolic-ref -q --short HEAD 2>/dev/null || true)
    if [ "$CURRENT_BRANCH" = "main" ]; then
        say "📌 Branch main – hole neueste Commits …" "📌 Branch main – fetching the latest commits …"
        git pull origin main
    else
        # Nach install.sh ist HEAD oft auf einem Tag (detached HEAD).
        # Dann: auf das aktuell neueste v*-Tag wechseln.
        LATEST_TAG=$(git tag -l 'v*' --sort=-v:refname 2>/dev/null | head -1)
        if [ -n "$LATEST_TAG" ] && git rev-parse "$LATEST_TAG" >/dev/null 2>&1; then
            say "📌 Aktualisiere auf Release $LATEST_TAG …" "📌 Switching to release $LATEST_TAG …"
            git checkout "$LATEST_TAG"
        else
            say "📌 Kein passendes v*-Tag – nutze Branch main …" "📌 No matching v* tag – using branch main …"
            if git show-ref --verify --quiet refs/heads/main; then
                git checkout main
            elif git show-ref --verify --quiet refs/remotes/origin/main; then
                git checkout -B main origin/main
            else
                say "❌ Weder v*-Tags noch origin/main gefunden. Prüfe das Remote 'origin'." \
                    "❌ Neither v* tags nor origin/main found. Check the remote 'origin'."
                exit 1
            fi
            git pull origin main
        fi
    fi
fi

VERSION_AFTER=$(cat VERSION 2>/dev/null | head -1 | tr -d '\r\n' || echo "?")

if [ "$VERSION_BEFORE" = "$VERSION_AFTER" ]; then
    say "ℹ️  Version unverändert: $VERSION_BEFORE" "ℹ️  Version unchanged: $VERSION_BEFORE"
else
    echo "⬆️  Version: $VERSION_BEFORE → $VERSION_AFTER"
fi

# Abbruch auf Wunsch, bevor etwas gebaut wurde: war ein Release ausgecheckt, dorthin zurueck. Sonst hielte der
# naechste Lauf die neue Version fuer die laufende und zeigte Warnbox und Versionswechsel nicht mehr.
cancel_update() {
    if [ -n "$GIT_BEFORE" ] && [ -z "$CURRENT_BRANCH" ] && git checkout -q "$GIT_BEFORE" 2>/dev/null; then
        say "Update abgebrochen. Version $VERSION_BEFORE läuft unverändert weiter." \
            "Update cancelled. Version $VERSION_BEFORE keeps running unchanged."
    else
        say "Update abgebrochen. Die Container laufen unverändert weiter, der neue Code liegt schon im Ordner.
   Fortsetzen: ./update.sh --skip-fetch --rebuild" \
            "Update cancelled. The containers keep running unchanged, the new code is already in the folder.
   To continue: ./update.sh --skip-fetch --rebuild"
    fi
}
# Strg-C bis zum Bauen zaehlt wie "Nein"; ein halber Dump saehe sonst aus wie ein vollstaendiger.
DUMP_PART=""
trap 'echo; [ -z "$DUMP_PART" ] || rm -f -- "$DUMP_PART"; cancel_update; exit 130' INT

# ----------------------------------------------------------------------------
# JWT-Secret-Hinweis
# ----------------------------------------------------------------------------
if [ -f .env ] && ! grep -qE '^JWT_SECRET_KEY=.+' .env; then
    echo ""
    say "⚠️  Hinweis: JWT_SECRET_KEY ist in .env nicht gesetzt.
    Das Backend nutzt dann einen automatisch erzeugten Schlüssel aus dem Daten-Volume (backend_data).
    Empfohlen: echo \"JWT_SECRET_KEY=\$(openssl rand -hex 64)\" >> .env  (danach einmal neu anmelden)" \
        "⚠️  Note: JWT_SECRET_KEY is not set in .env.
    The backend then uses an automatically created key from the data volume (backend_data).
    Recommended: echo \"JWT_SECRET_KEY=\$(openssl rand -hex 64)\" >> .env  (sign in once more afterwards)"
    echo ""
fi

# ----------------------------------------------------------------------------
# Hinweis ab v2.4.1: Reset-Mails brauchen die oeffentliche App-Basis-URL
# ----------------------------------------------------------------------------
if [ -f .env ] && ! grep -qE '^WEBAUTHN_ORIGIN=.+' .env; then
    say "ℹ️  Links zum Zurücksetzen des Passworts werden nur aus der öffentlichen Basis-URL gebaut.
    Bitte prüfen: Einstellungen → Profil → Öffentliche Basis-URL (z. B. https://dns.example.com).
    Alternativ WEBAUTHN_ORIGIN=https://<dein-host> in der .env setzen." \
        "ℹ️  Password reset links are built only from the public base URL.
    Please check: Settings → Profile → Public base URL (e.g. https://dns.example.com).
    Or set WEBAUTHN_ORIGIN=https://<your-host> in .env."
    echo ""
fi

# ----------------------------------------------------------------------------
# Major-Version-Sprung -> aktive Bestätigung verlangen
# ----------------------------------------------------------------------------
extract_major() { echo "${1#v}" | cut -d. -f1; }
MAJOR_BEFORE=$(extract_major "$VERSION_BEFORE")
MAJOR_AFTER=$(extract_major "$VERSION_AFTER")
# Sprung von < 3 auf >= 3 (Verschluesselung der Geheimnisse, Downgrade-Grenze)
is_major_30_jump() {
    [[ "$MAJOR_BEFORE" =~ ^[0-9]+$ ]] && [[ "$MAJOR_AFTER" =~ ^[0-9]+$ ]] \
        && [ "$MAJOR_BEFORE" -lt 3 ] && [ "$MAJOR_AFTER" -ge 3 ]
}
if [ -n "$MAJOR_BEFORE" ] && [ -n "$MAJOR_AFTER" ] \
   && [ "$MAJOR_BEFORE" != "?" ] && [ "$MAJOR_AFTER" != "?" ] \
   && [ "$MAJOR_BEFORE" != "$MAJOR_AFTER" ]; then
    echo ""
    echo "════════════════════════════════════════════════════"
    say "  ⚠️  MAJOR-VERSION-SPRUNG: $VERSION_BEFORE → $VERSION_AFTER
  Bitte CHANGELOG / README lesen, BEVOR du fortfährst." \
        "  ⚠️  MAJOR VERSION CHANGE: $VERSION_BEFORE → $VERSION_AFTER
  Please read the changelog / README BEFORE you continue."
    echo "  https://github.com/29barra29/PowerDNS-PDNS-MANAGER/releases"
    if is_major_30_jump; then
        echo "  ──────────────────────────────────────────────────"
        say "  Upgrade auf 3.0 – Ablauf und Prüfliste: INSTALL.md → \"Upgrade von 2.x auf 3.0\"
  • Geheimnisse: 3.0 verschlüsselt beim ersten Start alle gespeicherten Geheimnisse
    (PowerDNS-API-Keys, SMTP-Passwort, Captcha-Secret, Webhook-Secrets und -URLs,
    2FA-Geheimnisse) in der Datenbank.
  • Schlüssel: SECRET_ENCRYPTION_KEY in der .env oder automatisch erzeugt in
    /app/data/.secret_key (Volume backend_data). Im zweiten Fall legt dieses Skript
    nach dem Start eine Kopie im Schlüssel-Backup-Verzeichnis ab:
      $KEY_BACKUP_DIR   (änderbar per PDNSMGR_KEY_BACKUP_DIR)
    – nie im Stack-Ordner, nie neben dem Dump. Dieses Verzeichnis bzw. die .env
    getrennt vom DB-Backup sichern: Ohne Schlüssel sind die Geheimnisse aus einem
    DB-Backup NICHT lesbar.
  • Der Dump von vor dem Update enthält die Geheimnisse noch im Klartext.
  • Downgrade-Grenze: zurück auf 2.4.x nur mit dem DB-Dump von vorher oder nach
      python -m app.cli.secrets prepare-downgrade --yes
    (im 3.0-Backend-Container, siehe INSTALL.md → \"Downgrade auf 2.4.x\").
    Konten mit SSO-/LDAP-Anmeldung können sich unter 2.4.x nicht anmelden.
  • Einstellungen, Token- und Webhook-Verwaltung nur noch per Browser-Anmeldung
    (nicht mehr per Panel-Token); Admin-Endpunkte per Token nur mit allow_admin.
  • Webhooks werden ab 3.0 wirklich zugestellt (2.3.7–2.4.x nie) – Empfänger prüfen.
  • Neue Variablen (optional, die Standardwerte reichen): SECRET_ENCRYPTION_KEY,
    SECRET_ENCRYPTION_KEY_PREVIOUS, SECRET_ENCRYPTION_KEY_FILE, BACKGROUND_WORKERS_ENABLED,
    METRICS_TOKEN, SSO_ALLOW_INSECURE (nur Tests), PDNSMGR_KEY_BACKUP_DIR (dieses Skript).
  • /metrics ist neu und ohne Scrape-Token aus (404). Wer es nutzt: im Reverse-Proxy
    nur für den Prometheus-Server freigeben. /health zeigt Details nur noch lokal.
  • DynDNS hinter einem Reverse-Proxy: TRUST_PROXY_HEADERS=true (ggf. TRUSTED_PROXY_HOPS)
    in der .env – sonst sehen Rate-Limits und IP-Erkennung nur die Proxy-Adresse.
  • compose.yaml: fester DNS 8.8.8.8/8.8.4.4 entfällt (Resolver des Docker-Hosts,
    eigene per compose.override.yaml). Eigene DB: MariaDB ≥ 10.6 / MySQL ≥ 8.0 mit ALTER-Recht." \
            "  Upgrade to 3.0 – steps and checklist: INSTALL.en.md → \"Upgrading from 2.x to 3.0\"
  • Secrets: on its first start 3.0 encrypts all stored secrets
    (PowerDNS API keys, SMTP password, captcha secret, webhook secrets and URLs,
    2FA secrets) in the database.
  • Key: SECRET_ENCRYPTION_KEY in .env, or created automatically in
    /app/data/.secret_key (volume backend_data). In the second case this script stores
    a copy in the key backup directory after the start:
      $KEY_BACKUP_DIR   (change it with PDNSMGR_KEY_BACKUP_DIR)
    – never in the stack folder, never next to the dump. Back up this directory or .env
    separately from the database dump: without the key, the secrets in a
    database dump can NOT be read.
  • The dump from before the update still contains the secrets in plain text.
  • Downgrade limit: back to 2.4.x only with the dump from before or after
      python -m app.cli.secrets prepare-downgrade --yes
    (in the 3.0 backend container, see INSTALL.en.md → \"Downgrading to 2.4.x\").
    Accounts with SSO/LDAP sign-in cannot sign in under 2.4.x.
  • Settings, token and webhook management only with a browser sign-in
    (no longer with a panel token); admin endpoints by token only with allow_admin.
  • From 3.0 on webhooks are really delivered (never in 2.3.7–2.4.x) – check the receivers.
  • New variables (optional, the defaults are fine): SECRET_ENCRYPTION_KEY,
    SECRET_ENCRYPTION_KEY_PREVIOUS, SECRET_ENCRYPTION_KEY_FILE, BACKGROUND_WORKERS_ENABLED,
    METRICS_TOKEN, SSO_ALLOW_INSECURE (tests only), PDNSMGR_KEY_BACKUP_DIR (this script).
  • /metrics is new and off without a scrape token (404). If you use it: allow it in the
    reverse proxy only for the Prometheus server. /health shows details only locally.
  • DynDNS behind a reverse proxy: TRUST_PROXY_HEADERS=true (TRUSTED_PROXY_HOPS if needed)
    in .env – otherwise rate limits and IP detection only see the proxy address.
  • compose.yaml: the fixed DNS 8.8.8.8/8.8.4.4 is gone (resolver of the Docker host,
    your own via compose.override.yaml). Own database: MariaDB ≥ 10.6 / MySQL ≥ 8.0 with ALTER privilege."
    fi
    echo "════════════════════════════════════════════════════"
    if ! ask_yn "Trotzdem fortfahren?" "Continue anyway?" n; then
        cancel_update
        exit 0
    fi
fi

# ----------------------------------------------------------------------------
# Docker-Befehle (mit sudo-Fallback wie install.sh)
# ----------------------------------------------------------------------------
detect_docker

# ----------------------------------------------------------------------------
# Optional: DB-Dump anlegen, bevor irgendetwas neu gebaut wird
# ----------------------------------------------------------------------------
# Laeuft im DB-Container ($1 = Datenbankname). Das Passwort kommt aus dessen eigener Umgebung, ersatzweise von
# stdin (Wert aus der .env) – nie als Argument, sonst staende es in der Prozessliste des Hosts bzw. Containers.
# mariadb:11 bringt nur noch mariadb/mariadb-dump mit, aeltere Images mysql/mysqldump.
# Exit-Codes: 90 = kein Dump-Programm, 91 = Anmeldung als root gescheitert, sonst der des Dump-Programms.
# shellcheck disable=SC2016
DUMP_IN_CONTAINER='IFS= read -r envpw || true
cli=$(command -v mariadb || command -v mysql) || exit 90
dump=$(command -v mariadb-dump || command -v mysqldump) || exit 90
for pw in "${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" "$envpw"; do
    [ -n "$pw" ] || continue
    if MYSQL_PWD="$pw" "$cli" -u root -e "SELECT 1" >/dev/null 2>&1; then
        MYSQL_PWD="$pw" exec "$dump" --single-transaction --quick -u root "$1"
    fi
done
exit 91'

# Setzt BACKUP_DONE auf den Dateinamen; Rueckgabe 1 (mit Meldung), wenn kein Dump entstanden ist.
dump_database() {
    local file db_name db_cid rc=0 size
    # Container-ID via compose holen, damit wir nicht von einem festen Namen abhaengen.
    db_cid=$($COMPOSE_CMD ps -q mariadb 2>/dev/null || true)
    if [ -z "$db_cid" ]; then
        say "ℹ️  Der MariaDB-Container läuft nicht – kein Backup möglich." "ℹ️  The MariaDB container is not running – no backup possible."
        return 1
    fi
    file="backup_${VERSION_BEFORE}_$(date +%Y%m%d-%H%M%S).sql"
    db_name=$(env_value DB_NAME); db_name=${db_name:-dns_manager}
    say "→ Schreibe $file …" "→ Writing $file …"
    DUMP_PART="$file"
    # umask 077: der Dump enthaelt Passwort-Hashes und (vor 3.0) Geheimnisse im Klartext.
    ( umask 077; env_value DB_ROOT_PASSWORD | $DOCKER_CMD exec -i "$db_cid" sh -c "$DUMP_IN_CONTAINER" sh "$db_name" > "$file" 2>/dev/null ) || rc=$?
    DUMP_PART=""
    if [ "$rc" -eq 0 ] && [ -s "$file" ]; then
        chmod 600 "$file" 2>/dev/null || true
        size=$(du -h "$file" 2>/dev/null | cut -f1 || echo "?")
        say "✅ Backup ok ($size, nur für dich lesbar) – $file" "✅ Backup ok ($size, readable only by you) – $file"
        BACKUP_DONE="$file"
        return 0
    fi
    rm -f "$file"
    case "$rc" in
        90) say "⚠️  Kein Dump-Programm (mariadb-dump/mysqldump) im DB-Container gefunden.
    Bitte von Hand sichern (siehe INSTALL.md → Backup & Restore)." \
               "⚠️  No dump program (mariadb-dump/mysqldump) in the database container.
    Please back up by hand (see INSTALL.en.md → Backup & restore)." ;;
        91) say "⚠️  Backup fehlgeschlagen: Anmeldung als root abgelehnt (DB_ROOT_PASSWORD in der .env prüfen)." \
               "⚠️  Backup failed: login as root refused (check DB_ROOT_PASSWORD in .env)." ;;
        *) say "⚠️  Backup fehlgeschlagen (Container healthy? Platz auf der Festplatte?). Die unvollständige Datei ist gelöscht." \
               "⚠️  Backup failed (container healthy? disk space?). The incomplete file is removed." ;;
    esac
    return 1
}

BACKUP_DONE=""
if ! $SKIP_BACKUP && [ -f .env ]; then
    echo ""
    if ask_yn "💾 Vor dem Update einen DB-Dump anlegen?" "💾 Create a database dump before the update?" y; then
        if ! dump_database && ! ask_yn "Ohne Backup fortfahren?" "Continue without a backup?" n; then
            cancel_update
            exit 1
        fi
    fi
fi

# ----------------------------------------------------------------------------
# Build: --no-cache nur bei Versionswechsel ODER --rebuild
# (Spart bei kleinen Updates 3-5 Minuten Frontend/Backend-Rebuild.)
# ----------------------------------------------------------------------------
trap - INT
BUILD_FLAGS=()
if $FORCE_REBUILD || [ "$VERSION_BEFORE" != "$VERSION_AFTER" ]; then
    BUILD_FLAGS+=(--no-cache)
    say "📦 Baue backend neu (--no-cache) – das kann ein paar Minuten dauern …" \
        "📦 Rebuilding the backend (--no-cache) – this can take a few minutes …"
else
    say "📦 Baue backend (mit Cache) – Code-Änderungen kommen mit, Abhängigkeiten bleiben im Cache." \
        "📦 Building the backend (using the cache) – code changes are picked up, dependencies stay cached."
fi

$COMPOSE_CMD build "${BUILD_FLAGS[@]}" backend

# Daten- und Uploads-Volume dem App-User (UID 1001) geben, BEVOR das Backend startet: Installationen
# vor v2.3.3 haben sie als root angelegt. Ab 3.0 erzeugt das Backend beim ersten Start seinen
# Schluessel in /app/data – ohne Schreibrecht liefe es im unverschluesselten Notbetrieb.
$COMPOSE_CMD run --rm --no-deps -T --name "pdnsmgr-chown-$$" -u root backend \
    chown -R 1001:1001 /app/app/static_new/uploads /app/data >/dev/null 2>&1 || true

$COMPOSE_CMD up -d

# Uploads-Volume dem App-User (UID 1001) geben: Installationen vor v2.3.3 haben es als
# root angelegt, seitdem laeuft der Prozess ohne root -> Logo-Upload/JWT-Key-Datei wuerden
# mit "Permission denied" scheitern.
$COMPOSE_CMD exec -T -u root backend chown -R 1001:1001 /app/app/static_new/uploads /app/data 2>/dev/null || true

# ----------------------------------------------------------------------------
# Warten, bis das Backend gesund ist (lokal im Container, max. 120 s). Ein Startabbruch
# (z. B. "Start abgebrochen – Schluessel ...") wird hier sichtbar statt erst im Browser.
# ----------------------------------------------------------------------------
say "⏳ Warte auf das Backend (max. 120 s) …" "⏳ Waiting for the backend (max. 120 s) …"
HEALTH_OK=false
for _i in $(seq 1 60); do
    if $COMPOSE_CMD exec -T backend python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3).read()" >/dev/null 2>&1; then
        HEALTH_OK=true
        break
    fi
    sleep 2
done
if ! $HEALTH_OK; then
    echo ""
    say "❌ Das Backend ist nach 120 s nicht bereit. Letzte Log-Zeilen:" "❌ The backend is not ready after 120 s. Last log lines:"
    $COMPOSE_CMD logs --tail=60 backend 2>&1 || true
    echo ""
    say "   Meldet das Log 'Start abgebrochen – …', siehe INSTALL.md → Geheimnisse & Schlüssel
   bzw. https://pdns-manager.gemtecgames.com/docs/features/verschluesselung/
   Rollback: Dump einspielen und auf die vorherige Version wechseln (INSTALL.md → Start abgebrochen)." \
        "   If the log says 'Start aborted' / 'Start abgebrochen', see INSTALL.en.md → Secrets & keys
   or https://pdns-manager.gemtecgames.com/en/docs/features/verschluesselung/
   Rollback: restore the dump and switch to the previous version (INSTALL.en.md → Troubleshooting)."
    exit 1
fi

# Zusatzinfos des lokalen /health (nur ueber Loopback sichtbar): Verschluesselung, Migrationsfehler,
# nicht geladene Server. Aeltere Versionen liefern die Felder nicht – dann bleibt es still.
HEALTH_INFO=$($COMPOSE_CMD exec -T backend python -c "import json,urllib.request as u
d=json.load(u.urlopen('http://127.0.0.1:8000/health',timeout=5))
s=d.get('secrets') or {}
print('mode='+str(s.get('mode') or ''))
print('unreadable='+str(s.get('unreadable_values') or 0))
print('migration_errors='+str(len(d.get('migration_errors') or [])))
print('not_loaded='+','.join(sorted((d.get('servers_not_loaded') or {}).keys())))" 2>/dev/null || true)
HEALTH_MODE=$(printf '%s\n' "$HEALTH_INFO" | sed -n 's/^mode=//p')
HEALTH_UNREADABLE=$(printf '%s\n' "$HEALTH_INFO" | sed -n 's/^unreadable=//p')
HEALTH_MIGERR=$(printf '%s\n' "$HEALTH_INFO" | sed -n 's/^migration_errors=//p')
HEALTH_NOTLOADED=$(printf '%s\n' "$HEALTH_INFO" | sed -n 's/^not_loaded=//p')
if [ "$HEALTH_MODE" = "plaintext_fallback" ]; then
    say "⚠️  Geheimnisse werden NICHT verschlüsselt (Schlüsseldatei nicht beschreibbar). Beheben:" \
        "⚠️  Secrets are NOT encrypted (key file not writable). To fix it:"
    echo "   $COMPOSE_CMD exec -u root backend chown -R 1001:1001 /app/data && $COMPOSE_CMD restart backend"
fi
if [ -n "$HEALTH_UNREADABLE" ] && [ "$HEALTH_UNREADABLE" != "0" ]; then
    say "⚠️  $HEALTH_UNREADABLE gespeicherte Geheimnisse sind nicht lesbar – Einstellungen → Sicherheit zeigt, welche." \
        "⚠️  $HEALTH_UNREADABLE stored secrets cannot be read – Settings → Security shows which ones."
fi
if [ -n "$HEALTH_MIGERR" ] && [ "$HEALTH_MIGERR" != "0" ]; then
    say "⚠️  $HEALTH_MIGERR Datenbank-Migrationsschritte sind fehlgeschlagen – Details: $COMPOSE_CMD logs backend" \
        "⚠️  $HEALTH_MIGERR database migration steps failed – details: $COMPOSE_CMD logs backend"
fi
if [ -n "$HEALTH_NOTLOADED" ]; then
    say "⚠️  Nicht geladene PowerDNS-Server (API-Key fehlt/unlesbar): $HEALTH_NOTLOADED – unter Einstellungen → DNS-Server neu eintragen." \
        "⚠️  PowerDNS servers not loaded (API key missing/unreadable): $HEALTH_NOTLOADED – enter it again under Settings → DNS servers."
fi

say "✅ App-Update erfolgreich abgeschlossen!" "✅ Update completed successfully!"

# ----------------------------------------------------------------------------
# Schluessel fuer gespeicherte Geheimnisse sichern (nur bei neuem Fingerprint) [S7]
# ----------------------------------------------------------------------------
KEY_BACKUP_FILE=""
if ! $SKIP_KEY_BACKUP && [ "$HEALTH_MODE" = "encrypted" ]; then
    echo ""
    backup_secret_key ask || true
fi

if is_major_30_jump; then
    echo ""
    say "📋 Nach dem Update auf $VERSION_AFTER bitte prüfen:
   • Einstellungen → Sicherheit: Verschlüsselung aktiv, Schlüssel gesichert (Fingerprint vergleichen)." \
        "📋 Please check after the update to $VERSION_AFTER:
   • Settings → Security: encryption active, key backed up (compare the fingerprint)."
    if [ -n "$KEY_BACKUP_FILE" ]; then
        say "   • Schlüssel-Kopie: $KEY_BACKUP_FILE – getrennt vom Stack-Ordner und vom DB-Dump sichern." \
            "   • Key copy: $KEY_BACKUP_FILE – back it up separately from the stack folder and the dump."
    fi
    if [ -n "$BACKUP_DONE" ]; then
        say "   • Der Dump $BACKUP_DONE enthält die Geheimnisse noch im KLARTEXT –
     sicher verwahren oder löschen, sobald 3.0 läuft." \
            "   • The dump $BACKUP_DONE still contains the secrets in PLAIN TEXT –
     store it safely or delete it once 3.0 is running."
    fi
    say "   • Panel-Tokens prüfen und bei Bedarf einschränken; Webhook-Empfänger erhalten jetzt wirklich Zustellungen." \
        "   • Check panel tokens and restrict them if needed; webhook receivers now really get deliveries."
    if [ -f .env ] && ! grep -qiE '^TRUST_PROXY_HEADERS=(true|1|yes|on)[[:space:]]*$' .env; then
        say "   • Hinter einem Reverse-Proxy: TRUST_PROXY_HEADERS=true in die .env (DynDNS, Login-Sperren, Audit-IP),
     danach $COMPOSE_CMD up -d." \
            "   • Behind a reverse proxy: TRUST_PROXY_HEADERS=true in .env (DynDNS, login locks, audit IP),
     then $COMPOSE_CMD up -d."
    fi
    say "   • Vollständige Prüfliste: INSTALL.md → \"Direkt nach dem Update\"." \
        "   • Full checklist: INSTALL.en.md → \"Right after the update\"."
fi

# Neue Installationen binden den Port lokal; bestehende bleiben, wie sie sind. Nur ein Hinweis, nie eine Aenderung.
if [ -f .env ] && [ -z "$(env_value BIND_ADDR)" ]; then
    echo ""
    say "ℹ️  Das Panel ist auf allen Adressen dieses Servers erreichbar (BIND_ADDR nicht gesetzt). Mit Reverse-Proxy
    auf diesem Server: BIND_ADDR=127.0.0.1 in die .env, danach $COMPOSE_CMD up -d." \
        "ℹ️  The panel is reachable on all addresses of this server (BIND_ADDR not set). With a reverse proxy
    on this server: add BIND_ADDR=127.0.0.1 to .env, then $COMPOSE_CMD up -d."
fi
echo ""

# ----------------------------------------------------------------------------
# Status der Compose-Services anzeigen (generisch, ohne Container-Namen-Filter)
# ----------------------------------------------------------------------------
$COMPOSE_CMD ps --format "table {{.Service}}\t{{.Status}}" 2>/dev/null \
    || $DOCKER_CMD ps --format "table {{.Names}}\t{{.Status}}"
