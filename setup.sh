#!/bin/bash
# PDNS Manager - Setup-Assistent (Deutsch/Englisch): erzeugt oder aendert die .env.
# PDNS Manager - setup wizard (German/English): creates or changes the .env file.
#
#   ./setup.sh [--lang de|en]
#   ./setup.sh --print-access [--lang de|en]     nur anzeigen, wie das Panel erreichbar ist (liest die .env)
#
# install.sh ruft ./setup.sh --from-install <de|en> auf und uebergibt COMPOSE_CMD/DOCKER_CMD (ggf. mit sudo).
set -e
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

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
    say "PDNS Manager – Setup-Assistent: erzeugt oder ändert die .env in diesem Ordner.

  ./setup.sh [--lang de|en]                  Assistent starten
  ./setup.sh --print-access [--lang de|en]   nur anzeigen, wie das Panel erreichbar ist
  ./setup.sh --help                          diese Hilfe" \
        "PDNS Manager – setup wizard: creates or changes the .env file in this folder.

  ./setup.sh [--lang de|en]                  start the wizard
  ./setup.sh --print-access [--lang de|en]   only show how to reach the panel
  ./setup.sh --help                          this help"
}

FROM_INSTALL=false PRINT_ACCESS=false SHOW_HELP=false
while [ $# -gt 0 ]; do
    case "$1" in
        --from-install|--lang)
            case "${2:-}" in
                ''|-*) echo "$1: de | en" >&2; exit 2 ;;
            esac
            [ "$1" = --lang ] || FROM_INSTALL=true
            UI_LANG=$(lang_code "$2"); shift ;;
        --lang=*)       UI_LANG=$(lang_code "${1#--lang=}") ;;
        --print-access) PRINT_ACCESS=true ;;
        -h|--help)      SHOW_HELP=true ;;
        *) echo "Unbekannte Option / unknown option: $1  (./setup.sh --help)" >&2; exit 2 ;;
    esac
    shift
done
COMPOSE_CMD=${COMPOSE_CMD:-docker compose}
DOCKER_CMD=${DOCKER_CMD:-docker}

# Adressen dieses Servers, je Zeile "192.0.2.10 (eth0)"; ohne Docker-Bruecken. Leer, wenn "ip" fehlt (macOS).
local_addresses() {
    ip -4 -o addr show scope global 2>/dev/null | awk '{ sub("/.*", "", $4); print $4 " (" $2 ")" }' \
        | grep -vE '\((docker|br-|veth)' || true
}

# ------------------------------------------------------------------------------------------------
# So erreichst du das Panel: einziger Ort fuer diesen Text (install.sh: ./setup.sh --print-access)
# ------------------------------------------------------------------------------------------------
is_true() { case "$1" in [Tt][Rr][Uu][Ee]|1|[Yy][Ee][Ss]|[Oo][Nn]) return 0 ;; esac; return 1; }
print_access() {
    local bind port proxied=false secure=false host lan target net="" ssh_ip="" ssh_port="" ssh_opt="" me
    bind=$(env_value BIND_ADDR); bind=${bind:-0.0.0.0}
    port=$(env_value HOST_PORT); port=${port:-5380}
    is_true "$(env_value TRUST_PROXY_HEADERS)" && proxied=true
    is_true "$(env_value AUTH_COOKIE_SECURE)" && secure=true
    # Von diesem Skript erzeugte compose.override.yaml: Netz des Proxy-Containers
    [ ! -f compose.override.yaml ] || net=$(sed -n 's/^    name: "\(.*\)"  # pdnsmgr-setup$/\1/p' compose.override.yaml | head -n 1)
    # SSH_CONNECTION = "client-ip client-port server-ip server-port"
    read -r _ _ ssh_ip ssh_port <<< "${SSH_CONNECTION:-}" || true
    [ -z "$ssh_port" ] || [ "$ssh_port" = 22 ] || ssh_opt="-p $ssh_port "
    lan=$(local_addresses | head -n 1 | cut -d' ' -f1)
    # Per IPv6 angemeldet: fuer ssh passt die Adresse, der Port ist aber nur ueber IPv4 offen.
    case "$ssh_ip" in ''|*:*) ;; *) lan=$ssh_ip ;; esac
    lan=${lan:-<server-ip>}
    host=${ssh_ip:-$lan}
    case "$bind" in 127.*|localhost|0.0.0.0) target=127.0.0.1:$port ;; *) target=$bind:$port ;; esac
    me=${SUDO_USER:-$(id -un)}

    say "📌 So erreichst du das Panel:" "📌 How to reach the panel:"
    if $proxied; then
        if [ -n "$net" ]; then
            say "   Ziel im Reverse-Proxy: http://dns-manager-api:8000 (gemeinsames Docker-Netz $net)" \
                "   Reverse proxy target:  http://dns-manager-api:8000 (shared Docker network $net)"
            say "      Ein Proxy außerhalb von Docker nimmt http://$target" "      A proxy outside of Docker uses http://$target"
        else
            say "   Ziel im Reverse-Proxy: http://$target" "   Reverse proxy target:  http://$target"
            case "$bind" in
                127.*|localhost|0.0.0.0)
                    say "      Läuft der Proxy als Docker-Container, erreicht er 127.0.0.1 nicht. Er braucht ein gemeinsames
      Docker-Netz mit dem Panel (INSTALL.md → HTTPS mit Reverse-Proxy), das Ziel ist dann http://dns-manager-api:8000" \
                        "      A proxy that runs as a Docker container cannot reach 127.0.0.1. It needs a shared Docker network
      with the panel (INSTALL.en.md → HTTPS with a reverse proxy), the target is then http://dns-manager-api:8000" ;;
            esac
        fi
    fi
    case "$bind" in
        127.*|localhost|'[::1]'|::1)
            say "   Auf diesem Server: http://localhost:$port" "   On this server:    http://localhost:$port"
            say "   Von deinem Rechner über einen SSH-Tunnel (Fenster offen lassen), danach dort http://localhost:$port öffnen:" \
                "   From your computer through an SSH tunnel (keep the window open), then open http://localhost:$port there:"
            printf '      ssh %s-L %s:127.0.0.1:%s %s@%s\n' "$ssh_opt" "$port" "$port" "$me" "$host" ;;
        0.0.0.0|'[::]'|::)
            say "   Auf diesem Server: http://localhost:$port" "   On this server:    http://localhost:$port"
            say "   Aus dem Netz:      http://$lan:$port  (Port offen auf allen Adressen, ohne HTTPS)" \
                "   From the network:  http://$lan:$port  (port open on all addresses, without HTTPS)" ;;
        *)  $proxied || say "   Im Browser: http://$bind:$port" "   In the browser: http://$bind:$port" ;;
    esac
    case "$secure:$bind" in
        false:*|true:127.*|true:localhost|true:'[::1]'|true:::1) ;;
        *)  say "   Anmelden geht nur über die HTTPS-Adresse des Proxys, nicht direkt über http:// (AUTH_COOKIE_SECURE=true)." \
                "   Signing in only works through the HTTPS address of the proxy, not directly over http:// (AUTH_COOKIE_SECURE=true)." ;;
    esac
    say "   Ändern: BIND_ADDR in der .env (oder ./setup.sh), danach $COMPOSE_CMD up -d" \
        "   To change it: BIND_ADDR in .env (or ./setup.sh), then $COMPOSE_CMD up -d"
}

if $SHOW_HELP || $PRINT_ACCESS; then
    [ -n "$UI_LANG" ] || UI_LANG=$(lang_code "$(env_value DEFAULT_LANGUAGE)")
    if $SHOW_HELP; then usage; exit 0; fi
    if [ ! -r .env ]; then
        say "❌ Keine lesbare .env in $PWD – zuerst ./setup.sh ausführen." "❌ No readable .env in $PWD – run ./setup.sh first."
        exit 1
    fi
    print_access
    exit 0
fi

# ------------------------------------------------------------------------------------------------
# Start: Sprache, Voraussetzungen, vorhandene .env
# ------------------------------------------------------------------------------------------------
[ -n "$UI_LANG" ] || ask_lang "$(env_value DEFAULT_LANGUAGE)"

echo "================================================"
say "   🌐 PDNS Manager - Setup-Assistent" "   🌐 PDNS Manager - Setup wizard"
echo "================================================"
echo

command -v openssl >/dev/null 2>&1 || {
    say "❌ openssl fehlt – damit werden die Passwörter und Schlüssel erzeugt. Installieren: sudo apt install openssl" \
        "❌ openssl is missing – it generates the passwords and keys. Install it: sudo apt install openssl"
    exit 1
}

generate_password() { openssl rand -base64 32 | tr -d "=+/" | cut -c1-25; }
# Wert fuer die .env: einfache Anfuehrungszeichen verhindern, dass Compose $ ersetzt oder bei " #" abschneidet
quote() { case "$1" in *[!A-Za-z0-9_./:@%+=,-]*) printf "'%s'" "$1" ;; *) printf '%s' "$1" ;; esac; }
# set_env KEY WERT – in .env.tmp ersetzen (weitere Zeilen desselben Namens entfallen) oder anhaengen; Compose liest
# auch "export KEY=wert"
set_env() {
    K="$1" V="$2" awk 'BEGIN { k = ENVIRON["K"] "=" }
        index($0, k) == 1 || index($0, "export " k) == 1 {
            if (!done) print (index($0, k) == 1 ? "" : "export ") k ENVIRON["V"]
            done = 1; next }
        { print }
        END { if (!done) print k ENVIRON["V"] }' .env.tmp > .env.tmp2
    cat .env.tmp2 > .env.tmp; rm -f .env.tmp2
}
# ask_choice VAR anzahl standard – Auswahl 1..anzahl, fragt bei anderen Eingaben erneut
ask_choice() {
    local c
    while :; do
        ask c "   Auswahl [$3]: " "   Choice [$3]: " "$3"
        if [[ "$c" =~ ^[1-9]$ ]] && [ "$c" -le "$2" ]; then printf -v "$1" '%s' "$c"; return; fi
        say "   Bitte eine Zahl von 1 bis $2 eingeben." "   Please enter a number from 1 to $2."
    done
}

# new  = keine .env
# fill = .env ohne Datenbank-Passwoerter (z. B. frisch aus .env.example kopiert): fehlende Werte ergaenzen
# edit = eingerichtete Installation: nur Name und Erreichbarkeit aendern, sonst nichts anfassen. Neue Passwoerter
#        wuerden das Backend aussperren (MariaDB liest sie nur beim allerersten Start), ein neuer JWT-Schluessel
#        alle abmelden.
MODE=new BACKUP_FILE=""
if [ -e .env ]; then
    if [ ! -r .env ]; then
        say "❌ Die .env in $PWD ist für dich nicht lesbar (Besitzer?)." "❌ You cannot read the .env file in $PWD (owner?)."
        exit 1
    fi
    if [ -n "$(env_value DB_ROOT_PASSWORD)" ] && [ -n "$(env_value DB_PASSWORD)" ]; then
        MODE=edit
        say "⚠️  Es gibt schon eine eingerichtete .env." "⚠️  A configured .env already exists."
        ask_yn "Einstellungen ändern? Passwörter, Schlüssel und alle übrigen Einträge bleiben erhalten." \
               "Change settings? Passwords, keys and all other entries are kept." n || {
            say "Abgebrochen, nichts geändert." "Cancelled, nothing changed."; exit 1; }
    else
        MODE=fill
        say "ℹ️  Es gibt schon eine .env, aber ohne Datenbank-Passwörter." "ℹ️  An .env file exists, but without database passwords."
        ask_yn "Fehlende Werte ergänzen? Vorhandene Einträge bleiben erhalten." \
               "Fill in the missing values? Existing entries are kept." y || {
            say "Abgebrochen, nichts geändert." "Cancelled, nothing changed."; exit 1; }
    fi
fi

# Neue Passwoerter zu einem alten Datenbank-Volume (Ordner geloescht, Volume geblieben) = Backend ausgesperrt.
if [ "$MODE" != edit ]; then
    PROJECT=${COMPOSE_PROJECT_NAME:-$(env_value COMPOSE_PROJECT_NAME)}
    PROJECT=$(printf '%s' "${PROJECT:-$(basename "$PWD")}" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9_-' | sed 's/^[-_]*//')
    if $DOCKER_CMD volume inspect "${PROJECT}_mariadb_data" >/dev/null 2>&1; then
        say "⚠️  Von einer früheren Installation gibt es noch ein Datenbank-Volume: ${PROJECT}_mariadb_data
   Es behält die Passwörter aus der damaligen .env. Mit neuen Passwörtern kommt das Panel nicht in die Datenbank.
   • Daten behalten: die damalige .env (oder ihre Sicherung) in diesen Ordner kopieren, dann ./setup.sh
   • Neu anfangen, LÖSCHT die Daten der früheren Installation: $DOCKER_CMD volume rm ${PROJECT}_mariadb_data" \
            "⚠️  There is still a database volume from an earlier installation: ${PROJECT}_mariadb_data
   It keeps the passwords from the .env file used back then. With new passwords the panel cannot open the database.
   • Keep the data: copy that .env file (or its backup) into this folder, then run ./setup.sh
   • Start over, DELETES the data of the earlier installation: $DOCKER_CMD volume rm ${PROJECT}_mariadb_data"
        ask_yn "Trotzdem mit neuen Passwörtern weitermachen?" "Continue with new passwords anyway?" n || {
            say "Abgebrochen, nichts geändert." "Cancelled, nothing changed."; exit 1; }
    fi
fi

if [ "$MODE" != new ]; then
    BACKUP_FILE=".env.backup.$(date +%Y%m%d-%H%M%S)"
    ( umask 077; cp .env "$BACKUP_FILE" )
    chmod 600 "$BACKUP_FILE" 2>/dev/null || true
    say "✅ Sicherung: $BACKUP_FILE" "✅ Backup: $BACKUP_FILE"
fi
# Auch bei Abbruch (Strg-C, Fehler) keine halbfertige Datei liegen lassen
trap 'rm -f .env.tmp .env.tmp2 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM

# ------------------------------------------------------------------------------------------------
# Grundeinstellungen und Admin-Konto
# ------------------------------------------------------------------------------------------------
echo
say "📋 Grundeinstellungen" "📋 Basic settings"
DEFAULT_LANGUAGE=$(env_value DEFAULT_LANGUAGE)
if [ -z "$DEFAULT_LANGUAGE" ]; then
    DEFAULT_LANGUAGE=$UI_LANG
elif [ "$(lang_code "$DEFAULT_LANGUAGE")" != "$UI_LANG" ]; then
    if ask_yn "Standardsprache des Panels und der E-Mails auf Deutsch umstellen (bisher: $DEFAULT_LANGUAGE)?" \
              "Change the default language of the panel and the emails to English (so far: $DEFAULT_LANGUAGE)?" n; then
        DEFAULT_LANGUAGE=$UI_LANG
    fi
fi
OLD_NAME=$(env_value APP_NAME); OLD_NAME=${OLD_NAME:-PDNS Manager}
while :; do
    ask APP_NAME "Name des Panels (steht oben links) [$OLD_NAME]: " "Panel name (shown at the top left) [$OLD_NAME]: " "$OLD_NAME"
    [ "$APP_NAME" != "$OLD_NAME" ] || break   # bleibt, wie er in der .env steht, auch mit Hochkomma
    case "$APP_NAME" in
        *[\'\\]*) say "   Die Zeichen ' und \\ gehen hier nicht." "   The characters ' and \\ are not possible here." ;;
        *) break ;;
    esac
done

ADMIN_MODE="" ADMIN_PASSWORD="" ENABLE_REGISTRATION=$(env_value ENABLE_REGISTRATION)
if [ "$MODE" != edit ]; then
    echo
    say "👤 Wie soll das Admin-Konto entstehen?
   1) Passwort automatisch erzeugen (wird am Ende angezeigt)
   2) Beim ersten Besuch im Browser anlegen (empfohlen)
   3) Passwort jetzt festlegen" "👤 How should the admin account be created?
   1) Generate a password (shown at the end)
   2) Create it in the browser on the first visit (recommended)
   3) Set a password now"
    ask_choice ADMIN_MODE 3 2
    ENABLE_REGISTRATION=false
    case "$ADMIN_MODE" in
        1) ADMIN_PASSWORD=$(generate_password) ;;
        2) ENABLE_REGISTRATION=true ;;
        3) while :; do
               IFS= read -r -s -p "$(t "   Admin-Passwort (mindestens 8 Zeichen): " "   Admin password (at least 8 characters): ")" ADMIN_PASSWORD || exit 1; echo
               IFS= read -r -s -p "$(t "   Passwort wiederholen: " "   Repeat the password: ")" PASSWORD2 || exit 1; echo
               if [ "$ADMIN_PASSWORD" != "$PASSWORD2" ]; then
                   say "   ❌ Die Passwörter stimmen nicht überein." "   ❌ The passwords do not match."
               elif [ ${#ADMIN_PASSWORD} -lt 8 ] || [ ${#ADMIN_PASSWORD} -gt 128 ]; then
                   say "   ❌ Das Passwort braucht 8 bis 128 Zeichen." "   ❌ The password needs 8 to 128 characters."
               else
                   case "$ADMIN_PASSWORD" in
                       *[\'\\]*) say "   ❌ Die Zeichen ' und \\ gehen hier nicht (später im Panel schon)." \
                                     "   ❌ The characters ' and \\ are not possible here (later in the panel they are)." ;;
                       *) break ;;
                   esac
               fi
           done ;;
    esac
fi

# ------------------------------------------------------------------------------------------------
# Erreichbarkeit: Standard ist 127.0.0.1. Ohne BIND_ADDR gilt in compose.yaml 0.0.0.0 (bestehende Installationen).
# ------------------------------------------------------------------------------------------------
HOST_PORT=$(env_value HOST_PORT); HOST_PORT=${HOST_PORT:-5380}
PROXY_NET="" KEEP_ACCESS=false BIND_ADDR="" AUTH_COOKIE_SECURE=false TRUST_PROXY_HEADERS=false

valid_ip4() {
    [[ "$1" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
    local i
    # keine fuehrenden Nullen: Docker lehnt 192.0.2.010 ab
    for i in 1 2 3 4; do [ "$((10#${BASH_REMATCH[i]}))" = "${BASH_REMATCH[i]}" ] && [ "${BASH_REMATCH[i]}" -le 255 ] || return 1; done
}
ask_address() { # setzt BIND_ADDR auf eine Adresse dieses Servers
    local list
    list=$(local_addresses)
    if [ -n "$list" ]; then
        say "   Adressen dieses Servers:" "   Addresses of this server:"
        printf '%s\n' "$list" | sed 's/^/      /'
    fi
    while :; do
        ask BIND_ADDR "   Adresse: " "   Address: "
        if ! valid_ip4 "$BIND_ADDR" || [ "$BIND_ADDR" = 0.0.0.0 ]; then
            say "   Bitte eine einzelne IPv4-Adresse angeben, z. B. 192.0.2.10." "   Please enter a single IPv4 address, e.g. 192.0.2.10."
            continue
        fi
        case "$BIND_ADDR" in 127.*) return 0 ;; esac
        if [ -z "$list" ] || printf '%s\n' "$list" | cut -d' ' -f1 | grep -qxF "$BIND_ADDR"; then return 0; fi
        ask_yn "   $BIND_ADDR gehört gerade zu keiner Schnittstelle dieses Servers, der Container startet damit nicht. Trotzdem?" \
               "   $BIND_ADDR is not assigned to any interface of this server right now, the container will not start with it. Use it anyway?" n \
            && return 0
    done
}
ask_proxy_network() { # setzt PROXY_NET, leer = spaeter
    while :; do
        ask PROXY_NET "   Docker-Netz des Proxys (siehe: $DOCKER_CMD network ls), Enter = später: " \
                      "   Docker network of the proxy (see: $DOCKER_CMD network ls), Enter = later: " "-"
        case "$PROXY_NET" in
            -) PROXY_NET=""; return ;;
            bridge|host|none) say "   In \"$PROXY_NET\" finden sich Container nicht per Name. Es muss ein eigenes Netz sein." \
                                  "   Containers cannot find each other by name in \"$PROXY_NET\". It has to be a custom network." ;;
            [!A-Za-z0-9]*|*[!A-Za-z0-9_.-]*) say "   Das ist kein gültiger Netzname." "   That is not a valid network name." ;;
            *)  if ! $DOCKER_CMD network ls >/dev/null 2>&1 || $DOCKER_CMD network inspect "$PROXY_NET" >/dev/null 2>&1; then return; fi
                say "   Das Netz $PROXY_NET gibt es nicht – damit würde das Panel nicht starten." \
                    "   There is no network $PROXY_NET – the panel would not start with it." ;;
        esac
    done
}

echo
say "🌍 Wie erreichst du das Panel?" "🌍 How will you reach the panel?"
if [ "$MODE" = edit ]; then
    OLD_BIND=$(env_value BIND_ADDR); OLD_BIND=${OLD_BIND:-0.0.0.0}
    if ask_yn "Bisherige Einstellung behalten (Port $HOST_PORT auf $OLD_BIND$([ "$OLD_BIND" != 0.0.0.0 ] || echo ' = alle Adressen'))?" \
              "Keep the current setting (port $HOST_PORT on $OLD_BIND$([ "$OLD_BIND" != 0.0.0.0 ] || echo ' = all addresses'))?" y; then
        KEEP_ACCESS=true
    fi
fi
if $KEEP_ACCESS; then
    :
elif ask_yn "Über einen Reverse-Proxy mit HTTPS (Caddy, nginx, Traefik, Cloudflare Tunnel …)?" \
            "Through a reverse proxy with HTTPS (Caddy, nginx, Traefik, Cloudflare Tunnel …)?" n; then
    AUTH_COOKIE_SECURE=true TRUST_PROXY_HEADERS=true BIND_ADDR=127.0.0.1
    say "   Wo läuft der Proxy?
   1) direkt auf diesem Server
   2) als Docker-Container auf diesem Server (z. B. Nginx Proxy Manager, Traefik)
   3) auf einem anderen Rechner" "   Where does the proxy run?
   1) directly on this server
   2) as a Docker container on this server (e.g. Nginx Proxy Manager, Traefik)
   3) on another machine"
    ask_choice CHOICE 3 1
    case "$CHOICE" in
        2) ask_proxy_network ;;
        3) say "   Über welche Adresse dieses Servers erreicht ihn der Proxy (LAN oder VPN)?" \
               "   Which address of this server does the proxy use (LAN or VPN)?"
           ask_address ;;
    esac
else
    BIND_ADDR=127.0.0.1
    say "   1) nur auf diesem Server, von außen über einen SSH-Tunnel (empfohlen)
   2) über eine bestimmte Adresse dieses Servers (LAN oder VPN, unverschlüsselt)
   3) über alle Adressen (unverschlüsselt)" "   1) only on this server, from outside through an SSH tunnel (recommended)
   2) through one address of this server (LAN or VPN, unencrypted)
   3) through all addresses (unencrypted)"
    ask_choice CHOICE 3 1
    case "$CHOICE" in
        2) ask_address ;;
        3) say "   ⚠️  Das Panel ist dann aus jedem Netz erreichbar, an dem dieser Server hängt, bei einem Mietserver also aus
      dem ganzen Internet und ohne HTTPS. ufw/firewalld schützen nicht: Docker öffnet den Port an ihnen vorbei." \
               "   ⚠️  The panel can then be reached from every network this server is connected to, so on a rented server
      from the whole internet and without HTTPS. ufw/firewalld do not help: Docker opens the port past them."
           [ "$ENABLE_REGISTRATION" != true ] || say "      Solange es kein Admin-Konto gibt, kann jeder, der die Seite zuerst öffnet, eines anlegen." \
                                                     "      As long as there is no admin account, whoever opens the page first can create it."
           if ask_yn "   Wirklich auf allen Adressen öffnen?" "   Really open it on all addresses?" n; then
               BIND_ADDR=0.0.0.0
           else
               say "   Bleibt bei: nur auf diesem Server (127.0.0.1)." "   Staying with: only on this server (127.0.0.1)."
           fi ;;
    esac
fi

# ss sieht auch Ports von Docker (docker-proxy laeuft als root), lsof ohne root nicht.
port_busy() {
    if command -v ss >/dev/null 2>&1; then ss -ltnH 2>/dev/null | awk '{ print $4 }' | grep -qE "[:.]$1\$"
    elif command -v netstat >/dev/null 2>&1; then netstat -ltn 2>/dev/null | awk '{ print $4 }' | grep -qE "[:.]$1\$"
    else (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; fi
}
while [ "$MODE" != edit ] && port_busy "$HOST_PORT"; do
    say "⚠️  Port $HOST_PORT ist auf diesem Server schon belegt." "⚠️  Port $HOST_PORT is already in use on this server."
    NEXT_PORT=$((HOST_PORT + 1))
    while port_busy "$NEXT_PORT"; do NEXT_PORT=$((NEXT_PORT + 1)); done
    ask HOST_PORT "   Anderer Port [$NEXT_PORT]: " "   Other port [$NEXT_PORT]: " "$NEXT_PORT"
    if ! [[ "$HOST_PORT" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$HOST_PORT" -gt 65535 ]; then
        say "   Kein gültiger Port, ich nehme $NEXT_PORT." "   Not a valid port, using $NEXT_PORT."
        HOST_PORT=$NEXT_PORT
    fi
done

# ------------------------------------------------------------------------------------------------
# PowerDNS (nur bei der Ersteinrichtung: das Backend importiert PDNS_SERVERS genau einmal)
# ------------------------------------------------------------------------------------------------
PDNS_SERVERS=$(env_value PDNS_SERVERS)
if [ "$MODE" != edit ] && [ -z "$PDNS_SERVERS" ]; then
    echo
    say "🔌 PowerDNS-Server (optional, geht auch später im Panel: Einstellungen → DNS-Server)" \
        "🔌 PowerDNS server (optional, can be done later in the panel: Settings → DNS servers)"
    if ask_yn "Jetzt einen PowerDNS-Server eintragen?" "Add a PowerDNS server now?" n; then
        ask PDNS_NAME "   Name [server1]: " "   Name [server1]: " server1
        while :; do
            ask PDNS_URL "   API-URL (z. B. http://192.0.2.10:8081): " "   API URL (e.g. http://192.0.2.10:8081): "
            case "$PDNS_URL" in
                *//localhost*|*//127.*|*//0.0.0.0*|*'//[::1]'*)
                    say "   Das wäre der Panel-Container selbst. Läuft PowerDNS auf diesem Server, dessen LAN-Adresse angeben." \
                        "   That would be the panel container itself. If PowerDNS runs on this server, enter its LAN address." ;;
                http://?*|https://?*) break ;;
                *) say "   Bitte mit http:// oder https:// angeben." "   Please start with http:// or https://." ;;
            esac
        done
        while :; do
            IFS= read -r -s -p "$(t "   API-Key (Eingabe unsichtbar): " "   API key (input is hidden): ")" PDNS_API_KEY || exit 1; echo
            [ -z "$PDNS_API_KEY" ] || break
            say "   Ohne API-Key geht es nicht." "   It does not work without an API key."
        done
        case "$PDNS_NAME$PDNS_URL$PDNS_API_KEY" in
            *[\'\\,\|]*)
                say "   ⚠️  Die Zeichen ' \\ , und | sind in der .env nicht möglich. Bitte den Server später im Panel eintragen." \
                    "   ⚠️  The characters ' \\ , and | are not possible in .env. Please add the server later in the panel." ;;
            *)  PDNS_SERVERS="$PDNS_NAME|$PDNS_URL|$PDNS_API_KEY"
                say "   Hinweis: webserver-allow-from in der pdns.conf muss die Adresse erlauben, von der das Panel kommt
   (PowerDNS auf diesem Server: das Docker-Netz, z. B. 172.16.0.0/12)." \
                    "   Note: webserver-allow-from in pdns.conf must allow the address the panel connects from
   (PowerDNS on this server: the Docker network, e.g. 172.16.0.0/12)." ;;
        esac
    fi
fi

# ------------------------------------------------------------------------------------------------
# .env schreiben: erst .env.tmp, dann umbenennen – bei einem Abbruch bleibt die alte Datei unveraendert
# ------------------------------------------------------------------------------------------------
c() { printf '# %s\n' "$(t "$1" "$2")"; }
# Nur Anzeige im Panel (Einstellungen → Updates). Ein Pfad mit ' oder \ passt nicht in die .env und machte sie unlesbar.
INSTALL_PATH=$PWD
case "$INSTALL_PATH" in *[\'\\]*) INSTALL_PATH="" ;; esac
write_new_env() {
    c "PDNS Manager – Konfiguration, erzeugt von setup.sh am $(date +%Y-%m-%d)" "PDNS Manager – configuration, created by setup.sh on $(date +%Y-%m-%d)"
    c "Alle Variablen: .env.example und INSTALL.md → Umgebungsvariablen. Nach Änderungen: docker compose up -d" \
      "All variables: .env.example and INSTALL.en.md → Environment variables. After changes: docker compose up -d"
    printf 'APP_NAME=%s\nLOG_LEVEL=info\n' "$(quote "$APP_NAME")"
    c "Standardsprache des Panels und der E-Mails, Sprache von ./update.sh (de/en)" \
      "Default language of the panel and the emails, language of ./update.sh (de/en)"
    printf 'DEFAULT_LANGUAGE=%s\nINSTALL_PATH=%s\n\n' "$DEFAULT_LANGUAGE" "$(quote "$INSTALL_PATH")"
    c "Host-Adresse und Port des Panels: 127.0.0.1 = nur dieser Server, eine LAN-/VPN-Adresse, 0.0.0.0 = alle Adressen" \
      "Host address and port of the panel: 127.0.0.1 = this server only, a LAN/VPN address, 0.0.0.0 = all addresses"
    printf 'BIND_ADDR=%s\nHOST_PORT=%s\n\n' "$BIND_ADDR" "$HOST_PORT"
    c "Beide auf true, sobald HTTPS über einen Reverse-Proxy läuft (Port 5380 dann nicht öffentlich)" \
      "Set both to true once HTTPS runs through a reverse proxy (keep port 5380 private then)"
    printf 'AUTH_COOKIE_SECURE=%s\nTRUST_PROXY_HEADERS=%s\n' "$AUTH_COOKIE_SECURE" "$TRUST_PROXY_HEADERS"
    c "2, wenn z. B. Cloudflare VOR dem eigenen Proxy steht" "2 if e.g. Cloudflare sits in FRONT of your own proxy"
    printf 'TRUSTED_PROXY_HOPS=1\n'
    c "Öffentliche Adresse des Panels (Links in E-Mails, Passkeys), geht auch im Panel unter Einstellungen → Profil" \
      "Public address of the panel (links in emails, passkeys), can also be set in the panel under Settings → Profile"
    printf '# WEBAUTHN_ORIGIN=https://dns.example.com\n\n'
    c "Einrichtung des ersten Admins im Browser erlauben" "Allow creating the first admin in the browser"
    printf 'ENABLE_REGISTRATION=%s\n' "$ENABLE_REGISTRATION"
    if [ -n "$ADMIN_PASSWORD" ]; then
        c "Passwort des Benutzers admin – nach dem ersten Login entfernen" "Password of the user admin – remove it after the first login"
        printf 'INITIAL_ADMIN_PASSWORD=%s\n' "$(quote "$ADMIN_PASSWORD")"
    fi
    c "Schlüssel der Anmeldungen (ein Wechsel meldet alle ab)" "Key of the sign-ins (changing it signs everyone out)"
    printf 'JWT_SECRET_KEY=%s\n\n' "$(openssl rand -hex 64)"
    c "Schlüssel der gespeicherten Geheimnisse (API-Keys, SMTP, 2FA …): nie verlieren, getrennt vom DB-Backup sichern" \
      "Key of the stored secrets (API keys, SMTP, 2FA …): never lose it, back it up separately from the database dump"
    printf 'SECRET_ENCRYPTION_KEY=%s\n\n' "$(openssl rand -base64 32 | tr '+/' '-_')"
    c "Datenbank: nach dem ersten Start nicht mehr ändern" "Database: do not change after the first start"
    printf 'DB_ROOT_PASSWORD=%s\nDB_NAME=dns_manager\nDB_USER=dns_admin\nDB_PASSWORD=%s\n\n' "$(generate_password)" "$(generate_password)"
    c "PowerDNS-Server (name|url|api-key), wird nur beim ersten Start übernommen" "PowerDNS server (name|url|api-key), only read on the first start"
    printf 'PDNS_SERVERS=%s\n' "$(quote "$PDNS_SERVERS")"
}
umask 077
if [ "$MODE" = new ]; then
    write_new_env > .env.tmp
else
    cat .env > .env.tmp
    [ "$APP_NAME" = "$OLD_NAME" ] || set_env APP_NAME "$(quote "$APP_NAME")"
    [ "$(env_value DEFAULT_LANGUAGE)" = "$DEFAULT_LANGUAGE" ] || set_env DEFAULT_LANGUAGE "$DEFAULT_LANGUAGE"
    [ -z "$INSTALL_PATH" ] || [ -n "$(env_value INSTALL_PATH)" ] || set_env INSTALL_PATH "$(quote "$INSTALL_PATH")"
    if ! $KEEP_ACCESS; then
        set_env BIND_ADDR "$BIND_ADDR"
        set_env AUTH_COOKIE_SECURE "$AUTH_COOKIE_SECURE"
        set_env TRUST_PROXY_HEADERS "$TRUST_PROXY_HEADERS"
    fi
fi
if [ "$MODE" = fill ]; then
    set_env HOST_PORT "$HOST_PORT"
    set_env ENABLE_REGISTRATION "$ENABLE_REGISTRATION"
    [ -z "$ADMIN_PASSWORD" ] || set_env INITIAL_ADMIN_PASSWORD "$(quote "$ADMIN_PASSWORD")"
    [ "$PDNS_SERVERS" = "$(env_value PDNS_SERVERS)" ] || set_env PDNS_SERVERS "$(quote "$PDNS_SERVERS")"
    [ -n "$(env_value DB_ROOT_PASSWORD)" ] || set_env DB_ROOT_PASSWORD "$(generate_password)"
    [ -n "$(env_value DB_PASSWORD)" ] || set_env DB_PASSWORD "$(generate_password)"
    [ -n "$(env_value JWT_SECRET_KEY)" ] || set_env JWT_SECRET_KEY "$(openssl rand -hex 64)"
    if [ -z "$(env_value SECRET_ENCRYPTION_KEY)$(env_value SECRET_ENCRYPTION_KEY_FILE)" ]; then
        set_env SECRET_ENCRYPTION_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
    fi
fi
chmod 600 .env.tmp 2>/dev/null || true
mv -f .env.tmp .env

echo
say "✅ .env geschrieben (nur für dich lesbar). Sie enthält Passwörter und Schlüssel: getrennt von Datenbank-Backups sichern." \
    "✅ .env written (readable only by you). It holds passwords and keys: back it up separately from database dumps."

if [ -n "$PROXY_NET" ] && grep -qsF "    name: \"$PROXY_NET\"  # pdnsmgr-setup" compose.override.yaml; then
    PROXY_NET=""   # steht aus einem frueheren Lauf schon drin
fi
if [ -n "$PROXY_NET" ]; then
    for f in compose.override.yaml compose.override.yml docker-compose.override.yaml docker-compose.override.yml; do
        [ -e "$f" ] || continue
        say "ℹ️  $f gibt es schon. Bitte dort das Netz $PROXY_NET für den Dienst backend selbst ergänzen
   (INSTALL.md → Docker Compose anpassen → Weitere Variablen und eigenes Netz)." \
            "ℹ️  $f already exists. Please add the network $PROXY_NET to the service backend there yourself
   (INSTALL.en.md → Customising Docker Compose)."
        PROXY_NET=""
        break
    done
fi
if [ -n "$PROXY_NET" ]; then
    # Lesbar fuer alle (keine Geheimnisse); die Markierung am Zeilenende wertet print_access aus.
    ( umask 022; cat > compose.override.yaml <<EOF
# $(t "Von setup.sh erzeugt: Das Panel hängt zusätzlich im Docker-Netz des Reverse-Proxys." "Created by setup.sh: the panel also joins the Docker network of the reverse proxy.")
services:
  backend:
    networks:
      - dns-manager-net
      - proxy

networks:
  proxy:
    name: "$PROXY_NET"  # pdnsmgr-setup
    external: true
EOF
    )
    say "✅ compose.override.yaml erstellt: Das Panel hängt zusätzlich im Docker-Netz $PROXY_NET." \
        "✅ compose.override.yaml created: the panel also joins the Docker network $PROXY_NET."
fi

if [ "$ADMIN_MODE" = 1 ]; then
    echo
    say "⚠️  Admin-Zugang, jetzt notieren:
   Benutzername: admin
   Passwort:     $ADMIN_PASSWORD" "⚠️  Admin login, write it down now:
   Username: admin
   Password: $ADMIN_PASSWORD"
fi

# install.sh startet die Container selbst und zeigt danach --print-access.
if $FROM_INSTALL; then exit 0; fi

echo
say "🚀 Weiter:" "🚀 Next:"
say "   1. Container starten: cd \"$PWD\" && $COMPOSE_CMD up -d
      (Beim ersten Mal wird das Image gebaut, das dauert ein paar Minuten.)" \
    "   1. Start the containers: cd \"$PWD\" && $COMPOSE_CMD up -d
      (The first time this builds the image, which takes a few minutes.)"
case "$ADMIN_MODE" in
    2) say "   2. Panel öffnen und das Admin-Konto anlegen" "   2. Open the panel and create the admin account" ;;
    1|3) say "   2. Panel öffnen und als admin anmelden, danach INITIAL_ADMIN_PASSWORD aus der .env entfernen" \
             "   2. Open the panel and sign in as admin, then remove INITIAL_ADMIN_PASSWORD from .env" ;;
esac
echo
print_access
echo
say "📚 Anleitung: INSTALL.md  ·  Hilfe: https://github.com/29barra29/PowerDNS-PDNS-MANAGER/issues" \
    "📚 Guide: INSTALL.en.md  ·  Help: https://github.com/29barra29/PowerDNS-PDNS-MANAGER/issues"
