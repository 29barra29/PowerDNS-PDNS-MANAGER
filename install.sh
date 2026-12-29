#!/bin/bash
# PDNS Manager - Installation (Deutsch/Englisch): laedt das neueste Release, erzeugt die .env und startet die Container.
# PDNS Manager - installer (German/English): downloads the latest release, creates .env and starts the containers.
#
#   curl -sSLO https://raw.githubusercontent.com/29barra29/PowerDNS-PDNS-MANAGER/main/install.sh && bash install.sh
#   bash install.sh [--lang de|en]
set -e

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

GH_REPO="29barra29/PowerDNS-PDNS-MANAGER"
RAW_URL="https://raw.githubusercontent.com/${GH_REPO}/main/install.sh"

RED=$'\033[0;31m' GREEN=$'\033[0;32m' YELLOW=$'\033[1;33m' NC=$'\033[0m'
print_success() { printf '%s %s\n' "${GREEN}✓${NC}" "$(t "$1" "$2")"; }
print_error()   { printf '%s %s\n' "${RED}✗${NC}" "$(t "$1" "$2")"; }
print_info()    { printf '%s %s\n' "${YELLOW}→${NC}" "$(t "$1" "$2")"; }
banner() {
    echo "================================================"
    say "$1" "$2"
    echo "================================================"
}
usage() {
    say "PDNS Manager – Installation

  bash install.sh [--lang de|en]   installieren (stellt Fragen, Enter = Vorgabe)
  bash install.sh --help           diese Hilfe

Bestehende Installation aktualisieren: ./update.sh im Projektordner." \
        "PDNS Manager – installer

  bash install.sh [--lang de|en]   install (asks questions, Enter = default)
  bash install.sh --help           this help

To update an existing installation: ./update.sh in the project folder."
}

SHOW_HELP=false
while [ $# -gt 0 ]; do
    case "$1" in
        --lang)
            case "${2:-}" in
                ''|-*) echo "--lang: de | en" >&2; exit 2 ;;
            esac
            UI_LANG=$(lang_code "$2"); shift ;;
        --lang=*)  UI_LANG=$(lang_code "${1#--lang=}") ;;
        -h|--help) SHOW_HELP=true ;;
        *) echo "Unbekannte Option / unknown option: $1  (bash install.sh --help)" >&2; exit 2 ;;
    esac
    shift
done
if $SHOW_HELP; then
    [ -n "$UI_LANG" ] || UI_LANG=$(lang_code "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}")
    usage; exit 0
fi

# Per Pipe (curl … | bash) gibt es keine Eingabe fuer die Fragen.
if [ ! -t 0 ]; then
    # Sprache noch unbekannt, deshalb beide Zeilen
    echo "${RED}✗${NC} Dieses Skript stellt Fragen und läuft deshalb nicht per Pipe (| bash). Stattdessen:"   # static-ok: scripts-i18n
    echo "${RED}✗${NC} This script asks questions, so it does not run through a pipe (| bash). Use instead:"   # static-ok: scripts-i18n
    echo "  curl -sSLO $RAW_URL && bash install.sh"
    exit 1
fi

echo "================================================"
echo "   🌐 PDNS Manager - Installation"
echo "================================================"
echo
[ -n "$UI_LANG" ] || { ask_lang; echo; }

# ------------------------------------------------------------------------------------------------
# Voraussetzungen
# ------------------------------------------------------------------------------------------------
print_info "Prüfe Voraussetzungen …" "Checking prerequisites …"

IS_ROOT=false
if [ "$(id -u)" -eq 0 ]; then
    IS_ROOT=true
    print_info "Du bist als root angemeldet. Besser ist ein eigener Benutzer: Ordner und .env gehören sonst root, und
  ./update.sh läuft später auch nur als root. Benutzer für Docker freischalten: usermod -aG docker <name>, neu anmelden." \
               "You are signed in as root. A regular user is better: otherwise the folder and .env belong to root, and
  ./update.sh later only runs as root as well. Allow a user to use Docker: usermod -aG docker <name>, sign in again."
    ask_yn "Trotzdem als root installieren?" "Install as root anyway?" n || exit 1
fi

MISSING=""
for tool in git openssl; do command -v "$tool" >/dev/null 2>&1 || MISSING="$MISSING $tool"; done
if [ -n "$MISSING" ]; then
    print_error "Es fehlt:$MISSING (git für Download und Updates, openssl für Passwörter und Schlüssel)" \
                "Missing:$MISSING (git for the download and updates, openssl for passwords and keys)"
    say "  Installieren, z. B.: sudo apt install$MISSING" "  Install it, e.g.: sudo apt install$MISSING"
    exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
    print_error "Docker ist nicht installiert." "Docker is not installed."
    say "  Docker installieren: curl -fsSL https://get.docker.com | sh" "  Install Docker: curl -fsSL https://get.docker.com | sh"
    exit 1
fi
print_success "Docker gefunden" "Docker found"
if ! docker compose version >/dev/null 2>&1; then
    print_error "Das Compose-Plugin fehlt (docker compose). Das alte docker-compose reicht nicht." \
                "The Compose plugin is missing (docker compose). The old docker-compose is not enough."
    say "  Installieren, z. B.: sudo apt install docker-compose-plugin – sonst: https://docs.docker.com/compose/install/linux/" \
        "  Install it, e.g.: sudo apt install docker-compose-plugin – otherwise: https://docs.docker.com/compose/install/linux/"
    exit 1
fi
print_success "Docker Compose gefunden" "Docker Compose found"

DOCKER_CMD="docker" COMPOSE_CMD="docker compose"
if docker ps >/dev/null 2>&1; then
    print_success "Docker-Berechtigungen in Ordnung" "Docker permissions OK"
elif ! $IS_ROOT && command -v sudo >/dev/null 2>&1 && sudo docker ps >/dev/null 2>&1; then
    print_info "Docker braucht hier root-Rechte, ich nutze sudo." "Docker needs root rights here, using sudo."
    DOCKER_CMD="sudo docker" COMPOSE_CMD="sudo docker compose"
else
    print_error "Docker antwortet nicht: Der Dienst läuft nicht, oder dein Benutzer darf Docker nicht benutzen." \
                "Docker does not respond: the service is not running, or your user is not allowed to use Docker."
    say "  Dienst starten: sudo systemctl start docker
  Benutzer freischalten: sudo usermod -aG docker \$USER, danach neu anmelden" \
        "  Start the service: sudo systemctl start docker
  Allow your user: sudo usermod -aG docker \$USER, then sign in again"
    exit 1
fi

# Ordner geloescht? Nur wenn das sicher ist: in fremde Ordner (z. B. /root) kann ein normaler Benutzer nicht hineinsehen.
folder_gone() {
    local p="$1"
    [ -n "$p" ] && [ ! -e "$p" ] || return 1
    while [ ! -e "$p" ]; do p=$(dirname -- "$p"); done
    [ -x "$p" ]
}
# Die Containernamen sind fest: eine zweite Installation wuerde die erste stoeren.
EXISTING=$($DOCKER_CMD ps -a --filter 'name=^/dns-manager-(api|db)$' \
    --format '{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null | sort -u | tail -n 1 || true)
if [ -n "$($DOCKER_CMD ps -aq --filter 'name=^/dns-manager-(api|db)$' 2>/dev/null || true)" ]; then
    print_error "Auf diesem Server gibt es schon einen PDNS Manager (Container dns-manager-api/dns-manager-db)." \
                "This server already has a PDNS Manager (containers dns-manager-api/dns-manager-db)."
    say "  Aktualisieren: cd \"${EXISTING:-<projektordner>}\" && ./update.sh" \
        "  To update it: cd \"${EXISTING:-<project folder>}\" && ./update.sh"
    if folder_gone "$EXISTING"; then
        say "  Diesen Ordner gibt es hier nicht (mehr). Wird das Panel noch benutzt (z. B. über Dockge oder Portainer), dort
  aktualisieren. Sonst nur die alten Container entfernen, die Volumes mit den Daten bleiben dabei erhalten:
  $DOCKER_CMD rm -f dns-manager-api dns-manager-db – danach install.sh neu starten." \
            "  This folder does not exist here (any more). If the panel is still in use (e.g. through Dockge or Portainer),
  update it there. Otherwise remove only the old containers, the volumes with the data are kept:
  $DOCKER_CMD rm -f dns-manager-api dns-manager-db – then run install.sh again."
    fi
    say "  Es wurde nichts geändert." "  Nothing was changed."
    exit 1
fi

# ------------------------------------------------------------------------------------------------
# Ordner: nur neu oder leer. Vorhandene Dateien werden nie geloescht oder ueberschrieben.
# ------------------------------------------------------------------------------------------------
is_pdns_manager_dir() { [ -f "$1/setup.sh" ] && grep -qs 'dns-manager-api' "$1/compose.yaml"; }

echo
if is_pdns_manager_dir .; then
    print_info "Dieser Ordner enthält schon den PDNS Manager. Einrichten: ./setup.sh && $COMPOSE_CMD up -d" \
               "This folder already contains PDNS Manager. To set it up: ./setup.sh && $COMPOSE_CMD up -d"
    ask_yn "Trotzdem in einen weiteren Ordner installieren?" "Install into another folder anyway?" n || exit 1
fi
while :; do
    ask INSTALL_DIR "Installationsordner [./pdns-manager]: " "Installation folder [./pdns-manager]: " "./pdns-manager"
    # shellcheck disable=SC2088  # die Tilde kommt aus der Eingabe, die Shell ersetzt sie hier nicht
    case "$INSTALL_DIR" in
        '~')   INSTALL_DIR=$HOME ;;
        '~/'*) INSTALL_DIR="$HOME/${INSTALL_DIR#'~/'}" ;;
    esac
    if is_pdns_manager_dir "$INSTALL_DIR"; then
        ABS=$(cd -- "$INSTALL_DIR" && pwd)
        print_error "In $ABS liegt schon ein PDNS Manager. Es wurde nichts geändert." \
                    "There already is a PDNS Manager in $ABS. Nothing was changed."
        if [ -f "$INSTALL_DIR/.env" ]; then
            say "  Aktualisieren: cd \"$ABS\" && ./update.sh" "  To update it: cd \"$ABS\" && ./update.sh"
        else
            say "  Einrichten: cd \"$ABS\" && ./setup.sh && $COMPOSE_CMD up -d" "  To set it up: cd \"$ABS\" && ./setup.sh && $COMPOSE_CMD up -d"
        fi
        exit 1
    fi
    if [ -e "$INSTALL_DIR" ] && { [ ! -d "$INSTALL_DIR" ] || [ -n "$(ls -A -- "$INSTALL_DIR" 2>&1)" ]; }; then
        print_error "$INSTALL_DIR gibt es schon und ist nicht leer. Bitte einen neuen oder leeren Ordner angeben." \
                    "$INSTALL_DIR already exists and is not empty. Please enter a new or empty folder."
        continue
    fi
    if ! mkdir -p -- "$INSTALL_DIR"; then
        print_error "Der Ordner $INSTALL_DIR lässt sich nicht anlegen." "The folder $INSTALL_DIR cannot be created."
        continue
    fi
    break
done
cd -- "$INSTALL_DIR"
INSTALL_PATH_ABS=$(pwd)

# ------------------------------------------------------------------------------------------------
# Download: git clone, danach das neueste Release-Tag. Ohne Git-Ordner koennte ./update.sh nicht arbeiten,
# deshalb gibt es keinen Download als Archiv.
# ------------------------------------------------------------------------------------------------
print_info "Lade den PDNS Manager herunter …" "Downloading PDNS Manager …"
if ! CLONE_OUT=$(git clone "https://github.com/${GH_REPO}.git" . 2>&1); then
    print_error "git clone ist fehlgeschlagen. Meldung von git:" "git clone failed. Message from git:"
    printf '%s\n' "$CLONE_OUT" | sed 's/^/    /'
    say "  Internetverbindung, DNS und ggf. Proxy (https_proxy) prüfen, dann install.sh neu starten." \
        "  Check the internet connection, DNS and the proxy if you use one (https_proxy), then run install.sh again."
    exit 1
fi
LATEST_TAG=$(git tag -l 'v*' --sort=-v:refname 2>/dev/null | head -n 1)
if [ -n "$LATEST_TAG" ] && git checkout -q "$LATEST_TAG" 2>/dev/null; then
    print_success "Download abgeschlossen: Release $LATEST_TAG" "Download complete: release $LATEST_TAG"
else
    print_info "Kein Release gefunden, nutze den Entwicklungsstand (main)." "No release found, using the development version (main)."
fi

# ------------------------------------------------------------------------------------------------
# .env erzeugen und starten
# ------------------------------------------------------------------------------------------------
echo
if ! COMPOSE_CMD="$COMPOSE_CMD" DOCKER_CMD="$DOCKER_CMD" bash ./setup.sh --from-install "$UI_LANG"; then
    echo
    print_error "Die Einrichtung wurde nicht abgeschlossen. Der Download bleibt erhalten." \
                "The setup was not completed. The download is kept."
    say "  Weitermachen: cd \"$INSTALL_PATH_ABS\" && ./setup.sh && $COMPOSE_CMD up -d" \
        "  To continue: cd \"$INSTALL_PATH_ABS\" && ./setup.sh && $COMPOSE_CMD up -d"
    exit 1
fi

echo
print_info "Baue das Image und starte die Container. Das dauert beim ersten Mal ein paar Minuten …" \
           "Building the image and starting the containers. The first time this takes a few minutes …"
if ! $COMPOSE_CMD up -d; then
    echo
    print_error "Die Container konnten nicht gestartet werden, die Ursache steht in der Meldung darüber." \
                "The containers could not be started, see the message above for the reason."
    say "  Port belegt oder Adresse nicht vorhanden: BIND_ADDR/HOST_PORT in $INSTALL_PATH_ABS/.env ändern.
  Danach: cd \"$INSTALL_PATH_ABS\" && $COMPOSE_CMD up -d" \
        "  Port in use or address not available: change BIND_ADDR/HOST_PORT in $INSTALL_PATH_ABS/.env.
  Then: cd \"$INSTALL_PATH_ABS\" && $COMPOSE_CMD up -d"
    exit 1
fi

# Erst im Container pruefen (unabhaengig von der Port-Bindung), danach einmal ueber den Host-Port.
print_info "Warte auf das Backend (max. 120 s) …" "Waiting for the backend (max. 120 s) …"
HEALTH_OK=false
for _i in $(seq 1 60); do
    if $COMPOSE_CMD exec -T backend python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3).read()" >/dev/null 2>&1; then
        HEALTH_OK=true; break
    fi
    sleep 2
done
if ! $HEALTH_OK; then
    print_error "Das Backend ist nach 120 s nicht bereit. Letzte Log-Zeilen:" "The backend is not ready after 120 s. Last log lines:"
    $COMPOSE_CMD logs --tail=40 backend 2>&1 || true
    echo
    banner "   ⚠️  Installiert, aber das Backend läuft noch nicht" "   ⚠️  Installed, but the backend is not running yet"
    say "  Ordner: $INSTALL_PATH_ABS
  Logs:   $COMPOSE_CMD logs -f backend      Datenbank: $COMPOSE_CMD logs mariadb
  Meldet das Log 'Start abgebrochen – …': INSTALL.md → Troubleshooting → Start abgebrochen
  Hilfe:  https://github.com/${GH_REPO}/issues" \
        "  Folder: $INSTALL_PATH_ABS
  Logs:   $COMPOSE_CMD logs -f backend      Database: $COMPOSE_CMD logs mariadb
  If the log says 'Start aborted' / 'Start abgebrochen': INSTALL.en.md → Troubleshooting
  Help:   https://github.com/${GH_REPO}/issues"
    exit 1
fi
print_success "Backend ist bereit" "Backend is ready"

BIND=$(env_value BIND_ADDR); PORT=$(env_value HOST_PORT); PORT=${PORT:-5380}
case "$BIND" in ''|0.0.0.0) BIND=127.0.0.1 ;; esac
PORT_OK=true
if command -v curl >/dev/null 2>&1; then
    curl -fsS --noproxy '*' --max-time 10 "http://$BIND:$PORT/health" >/dev/null 2>&1 || PORT_OK=false
elif command -v wget >/dev/null 2>&1; then
    wget -q --no-proxy -T 10 -O /dev/null "http://$BIND:$PORT/health" 2>/dev/null || PORT_OK=false
fi

echo
if $PORT_OK; then
    banner "   ✅ Installation abgeschlossen" "   ✅ Installation complete"
else
    banner "   ⚠️  Installiert, aber der Port antwortet nicht" "   ⚠️  Installed, but the port does not respond"
    say "Das Backend läuft, ist über http://$BIND:$PORT aber nicht erreichbar. Port-Bindung prüfen: BIND_ADDR/HOST_PORT in
der .env, danach $COMPOSE_CMD up -d. Zugeordnete Ports zeigt: $COMPOSE_CMD ps" \
        "The backend is running, but it cannot be reached at http://$BIND:$PORT. Check the port binding: BIND_ADDR/HOST_PORT
in .env, then $COMPOSE_CMD up -d. To see the published ports: $COMPOSE_CMD ps"
fi
echo
# --print-access gibt es ab 3.0.2; aeltere Releases (install.sh neuer als das Release) kennen es nicht.
if grep -q -- '--print-access' setup.sh; then
    COMPOSE_CMD="$COMPOSE_CMD" DOCKER_CMD="$DOCKER_CMD" bash ./setup.sh --print-access --lang "$UI_LANG"
else
    say "📌 Adresse: http://$BIND:$PORT" "📌 Address: http://$BIND:$PORT"
fi
echo
say "📝 Nächste Schritte:
   1. Panel im Browser öffnen (Adresse siehe oben)" "📝 Next steps:
   1. Open the panel in your browser (address see above)"
SEC_ADMIN=false
if [ "$(env_value ENABLE_REGISTRATION)" = true ]; then
    say "   2. Admin-Konto anlegen – wer die Seite zuerst öffnet, legt es an" \
        "   2. Create the admin account – whoever opens the page first creates it"
else
    SEC_ADMIN=true
    say "   2. Als admin mit dem Passwort aus dem Setup anmelden (steht als INITIAL_ADMIN_PASSWORD in der .env)" \
        "   2. Sign in as admin with the password from the setup (stored as INITIAL_ADMIN_PASSWORD in .env)"
fi
say "   3. PowerDNS-Server eintragen: Einstellungen → DNS-Server" "   3. Add your PowerDNS servers: Settings → DNS servers"
echo
say "📚 Befehle im Ordner $INSTALL_PATH_ABS:
   Logs:     $COMPOSE_CMD logs -f
   Status:   $COMPOSE_CMD ps
   Stoppen:  $COMPOSE_CMD down
   Update:   ./update.sh" "📚 Commands in the folder $INSTALL_PATH_ABS:
   Logs:     $COMPOSE_CMD logs -f
   Status:   $COMPOSE_CMD ps
   Stop:     $COMPOSE_CMD down
   Update:   ./update.sh"
echo
say "🔒 Sicherheit:" "🔒 Security:"
if $SEC_ADMIN; then
    say "   - Admin-Passwort nach dem ersten Login ändern und INITIAL_ADMIN_PASSWORD aus der .env entfernen" \
        "   - Change the admin password after the first login and remove INITIAL_ADMIN_PASSWORD from .env"
fi
say "   - HTTPS über einen Reverse-Proxy einrichten (INSTALL.md → HTTPS mit Reverse-Proxy)
   - Die .env (mit SECRET_ENCRYPTION_KEY) getrennt von Datenbank-Backups sichern" \
    "   - Set up HTTPS with a reverse proxy (INSTALL.en.md → HTTPS with a reverse proxy)
   - Back up .env (with SECRET_ENCRYPTION_KEY) separately from database dumps"
echo
say "💡 Hilfe: https://github.com/${GH_REPO}/issues" "💡 Help: https://github.com/${GH_REPO}/issues"
