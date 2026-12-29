"""Faelle fuer install.sh, setup.sh und update.sh (Aufruf ueber scripts/e2e/installer-test.sh).

Jeder Fall laeuft je Sprache in einem eigenen Ordner und bekommt ein ``Case``-Objekt mit Helfern. Nur
Standardbibliothek; docker & Co. sind Attrappen (stubs/, gesteuert ueber STUB_*-Variablen).
"""
import argparse
import json
import os
import pathlib
import pty
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STUBS = HERE / "stubs"
REPO_URL = "https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git"
REAL_PATH = os.environ.get("PATH", "/usr/bin:/bin")
IDLE = float(os.environ.get("INSTALLER_TEST_IDLE", "15"))
FILES = ("install.sh", "setup.sh", "update.sh", "compose.yaml", ".env.example", ".gitignore", "VERSION")

# Deutsche Woerter, die in einer englischen Ausgabe nichts verloren haben (die Sprachauswahl ist zweisprachig).
GERMAN = re.compile(
    r"[äöüÄÖÜß„]|\b(und|oder|nicht|kein|keine|wird|werden|bitte|schon|dieser|dieses|deine?|dein|ist|Datei|Ordner|"
    r"Datenbank|Passwort|Einstellungen|Auswahl|Adresse|Sicherung|Weiter|abgebrochen|Dienst|Backend läuft|mit|von|auf)\b"
)
# ... und umgekehrt: englische Fragen und Meldungen in der deutschen Ausgabe
ENGLISH = re.compile(r"\b(Please|Choice|Address:|password|already|cancelled|Settings|the|reachable|Your)\b")
ALLOWED = re.compile(r"Sprache / Language:|\[1\] Deutsch|^English output: |^HEAD is now|^Previous HEAD|Start abgebrochen")


class Failure(AssertionError):
    pass


def check(cond, text):
    if not cond:
        raise Failure(text)


class Result:
    def __init__(self, out, rc, log):
        self.out, self.rc, self.log = out, rc, log

    def has(self, *texts):
        for t in texts:
            check(t in self.out, f"Ausgabe enthaelt nicht: {t!r}")

    def lacks(self, *texts):
        for t in texts:
            check(t not in self.out, f"Ausgabe enthaelt unerwartet: {t!r}")


class Case:
    """Arbeitsordner, Umgebung und Aufruf eines Falls."""

    def __init__(self, base, lang, origin):
        self.lang, self.origin = lang, origin
        self.dir = base
        self.home = base / "home"
        self.home.mkdir(parents=True)
        self.count = 0
        self.transcript = ""

    def t(self, de, en):
        return en if self.lang == "en" else de

    def project(self, name="stack", tag=None, env=None):
        """Projektordner: ohne tag Kopie der Skripte, mit tag ein Klon auf diesem Release."""
        d = self.dir / name
        if tag:
            git("clone", "-q", str(self.origin), str(d))
            git("-C", str(d), "remote", "set-url", "origin", REPO_URL)
            git("-C", str(d), "checkout", "-q", tag)
        else:
            d.mkdir()
            for f in FILES:
                shutil.copy2(ROOT / f, d / f)
        if env is not None:
            (d / ".env").write_text(env, encoding="utf-8")
        return d

    def run(self, cmd, cwd=None, answers=(), locale="C.UTF-8", tty=True, language=True, **stub):
        self.count += 1
        log = self.dir / f"docker-{self.count}.log"
        log.write_text("")
        env = {
            "PATH": f"{STUBS}:{REAL_PATH}", "HOME": str(self.home), "TERM": stub.pop("TERM", "xterm"),
            "LANG": locale, "LC_ALL": locale, "STUB_LOG": str(log),
            # Sicherheitsnetz: selbst ein echtes docker faende keinen Daemon
            "DOCKER_HOST": "tcp://127.0.0.1:1",
            "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": f"url.file://{self.origin}.insteadOf", "GIT_CONFIG_VALUE_0": REPO_URL,
            "GIT_CONFIG_KEY_1": "advice.detachedHead", "GIT_CONFIG_VALUE_1": "false",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
        }
        env.update({k: str(v) for k, v in stub.items()})
        cmd = [str(c) for c in cmd]
        out, rc = (run_pty if tty else run_pipe)(cmd, str(cwd or self.dir), env, answers)
        self.transcript += f"$ {' '.join(cmd)}\n{out}\n[exit {rc}]\n"
        res = Result(out, rc, log.read_text())
        if language:
            pattern = GERMAN if self.lang == "en" else ENGLISH
            for line in out.splitlines():
                m = pattern.search(line)
                check(not m or ALLOWED.search(line), f"falsche Sprache ({self.lang}): {line.strip()!r} [{m and m.group(0)}]")
        return res


def run_pty(cmd, cwd, env, answers):
    """Kommando in einem Pseudo-Terminal; answers = [(Regex der Frage, Antwort)], jeweils + Enter, in dieser Reihenfolge."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.chdir(cwd)
            os.execvpe(cmd[0], cmd, env)
        finally:
            os._exit(127)
    out, pos, todo, last, problem = b"", 0, list(answers), time.time(), None
    while True:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if ready:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            out, last = out + data, time.time()
        if todo and re.search(todo[0][0], out[pos:].decode("utf-8", "replace")):
            pos = len(out)
            os.write(fd, (todo.pop(0)[1] + "\n").encode())
            last = time.time()
        if time.time() - last > IDLE:
            problem = f"Skript wartet auf eine unerwartete Eingabe, offene Antworten: {todo}"
            os.kill(pid, signal.SIGKILL)
            break
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    text = out.decode("utf-8", "replace").replace("\r\n", "\n")
    if problem or todo:
        raise Failure((problem or f"Fragen nicht gestellt: {todo}") + f"\n--- Mitschrift ---\n{text}")
    return text, os.waitstatus_to_exitcode(status)


def run_pipe(cmd, cwd, env, answers):
    p = subprocess.run(cmd, cwd=cwd, env=env, input="".join(a + "\n" for a in answers), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=120)
    return p.stdout, p.returncode


def git(*args, **kw):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_CONFIG_COUNT": "0"}
    for who in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{who}_NAME"], env[f"GIT_{who}_EMAIL"] = "test", "test@example.com"
    env.pop("GIT_DIR", None)
    return subprocess.run(["git", *args], check=True, env=env, stdout=subprocess.PIPE, text=True, **kw).stdout


def build_origin(base):
    """Oertliches "GitHub": Releases 2.4.1, 9.0.0 und 9.0.1 mit den Skripten des Arbeitsstands."""
    src = base / "src"
    src.mkdir()
    git("init", "-q", "-b", "main", str(src))
    for version in ("2.4.1", "9.0.0", "9.0.1"):
        for f in FILES:
            shutil.copy2(ROOT / f, src / f)
        (src / "VERSION").write_text(version + "\n")
        git("-C", str(src), "add", "-A")
        git("-C", str(src), "commit", "-qm", version)
        git("-C", str(src), "tag", f"v{version}")
    origin = base / "origin.git"
    git("clone", "-q", "--bare", str(src), str(origin))
    return origin


def env_of(path):
    """.env wie Docker Compose lesen (nur was die Skripte schreiben): {KEY: wert}."""
    res = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if m:
            check(m[1] not in res, f"{m[1]} steht doppelt in der .env")
            v = m[2]
            res[m[1]] = v[1:-1] if v[:1] == "'" and v[-1:] == "'" else re.sub(r"\s+#.*$", "", v)
    return res


def compose_env(folder, keys):
    """Werte so, wie das echte Docker Compose sie aus der .env liest – None, wenn es kein Docker Compose gibt."""
    docker = shutil.which("docker", path=REAL_PATH)
    env = {"PATH": REAL_PATH, "HOME": str(folder), "DOCKER_HOST": "tcp://127.0.0.1:1"}
    if not docker or subprocess.run([docker, "compose", "version"], env=env, capture_output=True).returncode:
        return None
    f = folder / "dummy-compose.yaml"
    f.write_text("name: pdnsmgr-installer-test\nservices:\n  x:\n    image: none\n    environment:\n"
                 + "".join(f"      {k}: ${{{k}:-}}\n" for k in keys))
    out = subprocess.run([docker, "compose", "-f", str(f), "config", "--format", "json"], cwd=folder, env=env,
                         capture_output=True, text=True, check=True).stdout
    # "config" maskiert $ in seiner Ausgabe als $$
    return {k: v.replace("$$", "$") for k, v in json.loads(out)["services"]["x"]["environment"].items()}


# Antworten: (Regex, Eingabe). Beide Sprachen in einer Regex, damit jeder Fall in beiden Sprachen laeuft.
Q_LANG = r"\[1/2\] \[[12]\]: $"
Q_DIR = r"(Installationsordner|Installation folder) .*: $"
Q_NAME = r"(Name des Panels|Panel name).*: $"
Q_CHOICE = r"(Auswahl|Choice) \[\d\]: $"
Q_PROXY = r"(Über einen Reverse-Proxy|Through a reverse proxy).*: $"
Q_PDNS = r"(Jetzt einen PowerDNS-Server|Add a PowerDNS server now).*: $"
Q_KEEP = r"(Bisherige Einstellung behalten|Keep the current setting).*: $"
Q_CHANGE = r"(Einstellungen ändern\?|Change settings\?).*: $"
Q_DUMP = r"(DB-Dump anlegen|database dump before the update).*: $"
Q_KEY = r"(jetzt nach .* sichern\?|stored secrets to .* now\?).*: $"
Q_ADDR = r"(Adresse|Address): $"
ENTER_ONLY = [(Q_NAME, ""), (Q_CHOICE, ""), (Q_PROXY, ""), (Q_CHOICE, ""), (Q_PDNS, "")]
OLD_ENV = """# eigener Kommentar
APP_NAME=PDNS Manager
DEFAULT_LANGUAGE={lang}
JWT_SECRET_KEY=altes-jwt
DB_ROOT_PASSWORD=altes-root-pw
DB_NAME=eigene_db
DB_USER=eigener_user
DB_PASSWORD=altes-app-pw
WEBAUTHN_ORIGIN=https://dns.example.com
SECRET_ENCRYPTION_KEY=alter-schluessel
METRICS_TOKEN="ein token mit leerzeichen"
EIGENE_VARIABLE=bleibt
TRUSTED_PROXY_HOPS=2"""


# ---------------------------------------------------------------------------------------- setup.sh

def setup_enter_only(c):
    """Nur Enter: lokal gebunden, alle Schluessel gesetzt, .env nur fuer den Benutzer lesbar"""
    d = c.project()
    # aus einem fremden Ordner aufgerufen: die .env muss trotzdem im Projektordner landen
    r = c.run(["bash", d / "setup.sh", "--lang", c.lang], answers=ENTER_ONLY)
    check(r.rc == 0, f"exit {r.rc}")
    check(not (c.dir / ".env").exists(), ".env im falschen Ordner")
    e = env_of(d / ".env")
    check(stat.S_IMODE((d / ".env").stat().st_mode) == 0o600, ".env nicht 0600")
    check((e["BIND_ADDR"], e["HOST_PORT"]) == ("127.0.0.1", "5380"), "nicht lokal gebunden")
    check((e["AUTH_COOKIE_SECURE"], e["TRUST_PROXY_HEADERS"]) == ("false", "false"), "Proxy-Schalter falsch")
    check(e["ENABLE_REGISTRATION"] == "true" and "INITIAL_ADMIN_PASSWORD" not in e, "Admin-Modus falsch")
    check(e["DEFAULT_LANGUAGE"] == c.lang and e["INSTALL_PATH"] == str(d), "Sprache/Pfad falsch")
    check(len(e["SECRET_ENCRYPTION_KEY"]) == 44 and len(e["JWT_SECRET_KEY"]) == 128, "Schluessel fehlen")
    check(len(e["DB_PASSWORD"]) >= 20 and e["DB_PASSWORD"] != e["DB_ROOT_PASSWORD"], "DB-Passwoerter fehlen")
    if c.lang == "en":
        m = GERMAN.search((d / ".env").read_text(encoding="utf-8"))
        check(not m, f"deutscher Text in der englischen .env: {m and m.group(0)}")
    r.has("ssh -L 5380:127.0.0.1:5380 tester@192.0.2.10", f'cd "{d}" && docker compose up -d')
    check(not list(d.glob(".env.*tmp*")), "temporaere Datei uebrig")


def setup_language_question(c):
    """Sprachfrage: Vorgabe aus der Locale, Enter nimmt sie"""
    d = c.project()
    loc = c.t("de_DE.UTF-8", "en_US.UTF-8")
    r = c.run(["./setup.sh"], cwd=d, locale=loc, answers=[(Q_LANG, "")] + ENTER_ONLY)
    r.has(c.t("[1/2] [1]:", "[1/2] [2]:"))
    check(env_of(d / ".env")["DEFAULT_LANGUAGE"] == c.lang, "Sprache nicht uebernommen")


def setup_no_input(c):
    """Ohne Terminal gelten die Vorgaben (kein Haengen, kein offener Port)"""
    d = c.project()
    r = c.run(["bash", d / "setup.sh", "--lang", c.lang], tty=False)
    check(r.rc == 0 and env_of(d / ".env")["BIND_ADDR"] == "127.0.0.1", "Vorgaben nicht uebernommen")


def setup_proxy_container(c):
    """Proxy im Container: gemeinsames Netz per compose.override.yaml, Port bleibt lokal"""
    d = c.project()
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, STUB_NETWORKS="proxy-netz", answers=[
        (Q_NAME, "Mein Panel"), (Q_CHOICE, "1"), (Q_PROXY, "y"), (Q_CHOICE, "2"),
        (r"network ls\).*: $", "bridge"), (r"network ls\).*: $", "no-such-net"), (r"network ls\).*: $", "proxy-netz"),
        (Q_PDNS, "nein")])
    e = env_of(d / ".env")
    check((e["BIND_ADDR"], e["AUTH_COOKIE_SECURE"], e["TRUST_PROXY_HEADERS"]) == ("127.0.0.1", "true", "true"), str(e))
    r.has("http://dns-manager-api:8000", e["INITIAL_ADMIN_PASSWORD"])
    o = (d / "compose.override.yaml").read_text(encoding="utf-8")
    check('name: "proxy-netz"' in o and "external: true" in o and "- dns-manager-net" in o, o)
    r = c.run(["./setup.sh", "--print-access"], cwd=d)
    check(r.rc == 0, "print-access")
    r.has("http://dns-manager-api:8000")
    # noch einmal mit demselben Netz: nichts zu tun, kein Auftrag, es von Hand zu ergaenzen
    again = [(Q_CHANGE, "y"), (Q_NAME, ""), (Q_KEEP, "n"), (Q_PROXY, "y")]
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, STUB_NETWORKS="proxy-netz",
              answers=again + [(Q_CHOICE, "2"), (r"network ls\).*: $", "proxy-netz")])
    r.lacks("compose.override.yaml")
    check((d / "compose.override.yaml").read_text(encoding="utf-8") == o, "compose.override.yaml veraendert")
    # Proxy ist auf den Server selbst umgezogen: der erreicht den Containernamen nicht
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=again + [(Q_CHOICE, "1")])
    r.has("http://127.0.0.1:5380")


def setup_proxy_remote(c):
    """Proxy auf einem anderen Rechner: Adresse dieses Servers, Eingabe wird geprueft"""
    d = c.project()
    anyway = r"(Trotzdem\?|Use it anyway\?).*: $"
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=[
        (Q_NAME, ""), (Q_CHOICE, "7"), (Q_CHOICE, "2"), (Q_PROXY, "ja" if c.lang == "de" else "yes"), (Q_CHOICE, "3"),
        (Q_ADDR, "quatsch"), (Q_ADDR, "300.1.1.1"), (Q_ADDR, "192.0.2.010"), (Q_ADDR, "192.0.2.99"), (anyway, ""),
        # Teil von 192.0.2.10, aber keine Adresse dieses Servers
        (Q_ADDR, "2.0.2.10"), (anyway, ""), (Q_ADDR, "192.0.2.10"), (Q_PDNS, "")])
    e = env_of(d / ".env")
    check((e["BIND_ADDR"], e["TRUST_PROXY_HEADERS"]) == ("192.0.2.10", "true"), str(e))
    r.has("http://192.0.2.10:5380", "198.51.100.7 (wg0)")
    r.lacks("203.0.113.1 (docker0)", "ssh -L")


def setup_all_addresses(c):
    """0.0.0.0 nur nach Warnung und zweiter Bestaetigung"""
    d = c.project()
    ask = r"(Wirklich auf allen Adressen|Really open it on all addresses).*: $"
    c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=ENTER_ONLY[:3] + [(Q_CHOICE, "3"), (ask, ""), (Q_PDNS, "")])
    check(env_of(d / ".env")["BIND_ADDR"] == "127.0.0.1", "Enter darf den Port nicht oeffnen")
    (d / ".env").unlink()
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=ENTER_ONLY[:3] + [(Q_CHOICE, "3"), (ask, "y"), (Q_PDNS, "")])
    check(env_of(d / ".env")["BIND_ADDR"] == "0.0.0.0", "Bestaetigung nicht uebernommen")
    r.has("ufw/firewalld", "http://192.0.2.10:5380")


def setup_special_characters(c):
    """Sonderzeichen in Name, Passwort und API-Key kommen unveraendert bei Compose an"""
    d = c.project()
    name, pw, key = "Müller & Söhne #1 $HOME", 'geheim$HOME "x" #1 $$34 `id`', "key$1#2 &="
    pq = r"(Admin-Passwort|Admin password|Passwort wiederholen|Repeat the password).*: $"
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, language=False, answers=[
        (Q_NAME, "O'Brien"), (Q_NAME, name), (Q_CHOICE, "3"), (pq, "kurz"), (pq, "kurz"), (pq, pw), (pq, pw + "x"),
        (pq, "mit'hochkomma"), (pq, "mit'hochkomma"), (pq, pw), (pq, pw), (Q_PROXY, ""), (Q_CHOICE, ""),
        (Q_PDNS, "j"), (r"Name \[server1\]: $", "ns1"), (r"API.URL.*: $", "http://localhost:8081"),
        (r"API.URL.*: $", "192.0.2.53:8081"), (r"API.URL.*: $", "http://192.0.2.53:8081"),
        (r"API.[Kk]ey.*: $", ""), (r"API.[Kk]ey.*: $", key)])
    check(r.rc == 0, f"exit {r.rc}")
    r.lacks(pw, key)
    want = {"APP_NAME": name, "INITIAL_ADMIN_PASSWORD": pw, "PDNS_SERVERS": f"ns1|http://192.0.2.53:8081|{key}"}
    e = env_of(d / ".env")
    check({k: e[k] for k in want} == want, str(e))
    real = compose_env(d, list(want))
    if real is None:
        print("      (docker compose nicht vorhanden: Pruefung mit dem echten Compose entfaellt)")
    else:
        check(real == want, f"Docker Compose liest andere Werte: {real}")


def setup_existing_env(c):
    """Bestehende .env: Passwoerter, Schluessel, eigene Zeilen und die Port-Bindung bleiben"""
    old = OLD_ENV.format(lang=c.lang)
    d = c.project(env=old)
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=[(Q_CHANGE, "")])
    check(r.rc == 1 and (d / ".env").read_text() == old and not list(d.glob(".env.backup*")), "Enter darf nichts aendern")
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=[(Q_CHANGE, "y"), (Q_NAME, "Neuer Name"), (Q_KEEP, "")])
    check(r.rc == 0, f"exit {r.rc}")
    want = {**env_of_text(old), "APP_NAME": "Neuer Name", "INSTALL_PATH": str(d)}
    check(env_of(d / ".env") == want, f"andere Werte veraendert: {env_of(d / '.env')}")
    check("# eigener Kommentar" in (d / ".env").read_text(), "Kommentar verloren")
    backup = list(d.glob(".env.backup.*"))
    check(len(backup) == 1 and backup[0].read_text() == old and stat.S_IMODE(backup[0].stat().st_mode) == 0o600, "Sicherung")
    r.has(c.t("0.0.0.0 = alle Adressen", "0.0.0.0 = all addresses"))
    # Bindung bewusst aendern: nur die drei Schalter kommen dazu
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=[
        (Q_CHANGE, "y"), (Q_NAME, ""), (Q_KEEP, "n"), (Q_PROXY, "y"), (Q_CHOICE, "")])
    want.update(BIND_ADDR="127.0.0.1", AUTH_COOKIE_SECURE="true", TRUST_PROXY_HEADERS="true")
    check(env_of(d / ".env") == want, f"unerwartet: {env_of(d / '.env')}")


def setup_apostrophe(c):
    """Hochkomma im vorhandenen Namen bleibt mit Enter; im Ordnernamen macht es die .env nicht unlesbar"""
    old = OLD_ENV.format(lang=c.lang).replace("APP_NAME=PDNS Manager", "APP_NAME=O'Brien DNS")
    d = c.project(env=old)
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=[(Q_CHANGE, "y"), (Q_NAME, ""), (Q_KEEP, "")])
    check(r.rc == 0 and "\nAPP_NAME=O'Brien DNS\n" in (d / ".env").read_text(), "Name nicht behalten")
    d = c.project("bob's panel")
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=ENTER_ONLY)
    check(r.rc == 0 and env_of(d / ".env")["INSTALL_PATH"] == "", "Pfad mit Hochkomma in der .env")
    compose_env(d, ["DB_PASSWORD"])     # wirft, wenn Docker Compose die .env nicht lesen kann


def setup_export_lines(c):
    """"export KEY=wert" (Compose liest das auch): gilt als eingerichtet, keine neuen Passwoerter daneben"""
    d = c.project(env="export DB_ROOT_PASSWORD=altes-root-pw\nexport DB_PASSWORD=altes-app-pw\nexport BIND_ADDR=0.0.0.0\n")
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, answers=[
        (Q_CHANGE, "y"), (Q_NAME, ""), (Q_KEEP, "n"), (Q_PROXY, ""), (Q_CHOICE, "")])
    text = (d / ".env").read_text()
    check(r.rc == 0 and text.count("DB_PASSWORD=") == 1 and "export DB_PASSWORD=altes-app-pw\n" in text, text)
    check("export BIND_ADDR=127.0.0.1\n" in text and text.count("BIND_ADDR=") == 1, text)
    real = compose_env(d, ["DB_PASSWORD", "BIND_ADDR"])
    check(real in (None, {"DB_PASSWORD": "altes-app-pw", "BIND_ADDR": "127.0.0.1"}), str(real))


def env_of_text(text):
    with tempfile.TemporaryDirectory() as tmp:
        p = pathlib.Path(tmp) / ".env"
        p.write_text(text, encoding="utf-8")
        return env_of(p)


def setup_env_example(c):
    """cp .env.example .env && ./setup.sh: fehlende Werte werden ergaenzt, nichts doppelt"""
    d = c.project()
    shutil.copy2(d / ".env.example", d / ".env")
    check(env_of(d / ".env")["BIND_ADDR"] == "127.0.0.1", ".env.example muss BIND_ADDR=127.0.0.1 aktiv enthalten")
    c.run(["./setup.sh", "--lang", c.lang], cwd=d,
          answers=[(r"(Fehlende Werte ergänzen|Fill in the missing values).*: $", "")] + ENTER_ONLY)
    e = env_of(d / ".env")
    check(e["DB_PASSWORD"] and e["DB_ROOT_PASSWORD"] and len(e["SECRET_ENCRYPTION_KEY"]) == 44 and e["JWT_SECRET_KEY"], str(e))
    check(e["BIND_ADDR"] == "127.0.0.1" and e["ENABLE_REGISTRATION"] == "true" and e["DEFAULT_LANGUAGE"] == c.lang, str(e))


def setup_busy_port(c):
    """Port belegt (auch durch Docker): der naechste freie wird vorgeschlagen"""
    d = c.project()
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, STUB_BUSY="5380 5381",
              answers=ENTER_ONLY[:4] + [(r"(Anderer|Other) .ort \[5382\]: $", "")] + ENTER_ONLY[4:])
    check(env_of(d / ".env")["HOST_PORT"] == "5382", "Port nicht uebernommen")
    r.has("5382:127.0.0.1:5382")


def setup_leftover_volume(c):
    """Datenbank-Volume einer frueheren Installation: keine neuen Passwoerter ohne Rueckfrage"""
    d = c.project("PDNS.Manager")
    r = c.run(["./setup.sh", "--lang", c.lang], cwd=d, STUB_VOLUME="pdnsmanager_mariadb_data",
              answers=[(r"(Trotzdem mit neuen Passwörtern|Continue with new passwords).*: $", "")])
    check(r.rc == 1 and not (d / ".env").exists(), "trotz altem Volume neue .env")


def setup_print_access(c):
    """--print-access: SSH-Port, eigener Port, offene und feste Adresse, nichts wird geschrieben"""
    d = c.project(env=f"DEFAULT_LANGUAGE={c.lang}\nBIND_ADDR='127.0.0.1' # nur hier\nHOST_PORT=8443\n")
    before = (d / ".env").read_bytes()
    r = c.run([d / "setup.sh", "--print-access"], SSH_CONNECTION="198.51.100.9 50000 203.0.113.5 2222")
    r.has("ssh -p 2222 -L 8443:127.0.0.1:8443 tester@203.0.113.5", "http://localhost:8443")
    check((d / ".env").read_bytes() == before, ".env veraendert")
    (d / ".env").write_text(f"DEFAULT_LANGUAGE={c.lang}\n")
    c.run([d / "setup.sh", "--print-access"]).has("http://192.0.2.10:5380", c.t("allen Adressen", "all addresses"))
    # per IPv6 angemeldet: der Port ist nur ueber IPv4 offen
    r = c.run([d / "setup.sh", "--print-access"], SSH_CONNECTION="2001:db8::9 50000 2001:db8::5 22")
    r.has("http://192.0.2.10:5380")
    r.lacks("2001:db8")
    (d / ".env").write_text("BIND_ADDR=198.51.100.7\nAUTH_COOKIE_SECURE=true\nTRUST_PROXY_HEADERS=true\n")
    r = c.run([d / "setup.sh", "--lang", c.lang, "--print-access"])
    r.has("http://198.51.100.7:5380", "AUTH_COOKIE_SECURE=true")
    (d / ".env").unlink()
    check(c.run([d / "setup.sh", "--lang", c.lang, "--print-access"]).rc == 1, "ohne .env muss exit 1 kommen")


# -------------------------------------------------------------------------------------- install.sh

def install_enter_only(c):
    """Nur Enter: klont das neueste Release, startet, zeigt den Zugang (auch mit unbekanntem TERM)"""
    r = c.run(["bash", ROOT / "install.sh"], locale=c.t("de_DE.UTF-8", "en_US.UTF-8"), TERM="xterm-gibtsnicht",
              answers=[(Q_LANG, ""), (Q_DIR, "")] + ENTER_ONLY)
    d = c.dir / "pdns-manager"
    check(r.rc == 0, f"exit {r.rc}")
    check((d / "VERSION").read_text().strip() == "9.0.1", "nicht das neueste Release")
    check(env_of(d / ".env")["DEFAULT_LANGUAGE"] == c.lang, "Sprache nicht uebergeben")
    check("docker compose up -d" in r.log, "nicht gestartet")
    r.has(c.t("Installation abgeschlossen", "Installation complete"), "ssh -L 5380:127.0.0.1:5380")
    r.lacks("/app/.initial-admin-password")
    check("http://127.0.0.1:5380/health" in r.log, "Host-Port nicht geprueft")


def install_all_answers(c):
    """Jede Antwort mit Enter: keine beantwortet die naechste Frage mit; eigene Adresse und eigener Port"""
    r = c.run(["bash", ROOT / "install.sh"], STUB_BUSY="5380", answers=[
        (Q_LANG, c.t("1", "2")), (Q_DIR, "~/dns/panel"), (Q_NAME, "Panel"), (Q_CHOICE, "1"), (Q_PROXY, "n"), (Q_CHOICE, "2"),
        (Q_ADDR, "198.51.100.7"), (r"(Anderer|Other) .ort \[5381\]: $", "6000"), (Q_PDNS, "n")])
    check(r.rc == 0, f"exit {r.rc}")
    e = env_of(c.home / "dns/panel/.env")
    check((e["BIND_ADDR"], e["HOST_PORT"], e["APP_NAME"]) == ("198.51.100.7", "6000", "Panel"), str(e))
    check("http://198.51.100.7:6000/health" in r.log, "Pruefung nicht ueber die gebundene Adresse")
    r.has("http://198.51.100.7:6000", "INITIAL_ADMIN_PASSWORD")


def install_foreign_folder(c):
    """Fremder Ordner mit Dateien wird nie angefasst"""
    f = c.dir / "mydata" / "important" / "file.txt"
    f.parent.mkdir(parents=True)
    f.write_text("wichtig")
    (c.dir / "leer").mkdir()
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang],
              answers=[(Q_DIR, "./mydata"), (Q_DIR, str(c.dir)), (Q_DIR, "./leer")] + ENTER_ONLY)
    check(r.rc == 0 and f.read_text() == "wichtig" and (c.dir / "leer" / ".env").exists(), "Ordner falsch behandelt")


def install_existing_folder(c):
    """Vorhandene Installation: Hinweis auf update.sh, keine Aenderung"""
    d = c.project("pdns-manager", env="DB_PASSWORD=x\n")
    (d / "backup_3.0.0.sql").write_text("dump")
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], answers=[(Q_DIR, "")])
    check(r.rc == 1 and (d / "backup_3.0.0.sql").exists() and (d / ".env").read_text() == "DB_PASSWORD=x\n", "veraendert")
    r.has(f'cd "{d}" && ./update.sh')
    check("up -d" not in r.log, "Container gestartet")


def install_existing_containers(c):
    """Container einer anderen Installation: Hinweis auf deren Ordner"""
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_EXISTING="/srv/pdns-manager")
    check(r.rc == 1 and not (c.dir / "pdns-manager").exists(), "nicht abgebrochen")
    r.has('cd "/srv/pdns-manager" && ./update.sh')
    # Ordner geloescht, Container uebrig: Weg nennen, der die Daten behaelt
    hint = "docker rm -f dns-manager-api dns-manager-db"
    c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_EXISTING=c.dir / "geloescht" / "panel").has(hint)
    (c.dir / "da").mkdir()
    c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_EXISTING=c.dir / "da").lacks(hint)
    if os.geteuid():    # root sieht alles; ein normaler Benutzer weiss es bei fremden Ordnern (z. B. /root) nicht
        (c.dir / "zu" / "panel").mkdir(parents=True)
        (c.dir / "zu").chmod(0)
        try:
            c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_EXISTING=c.dir / "zu" / "panel").lacks(hint)
        finally:
            (c.dir / "zu").chmod(0o700)


def install_backend_down(c):
    """Backend wird nicht bereit: keine Erfolgsmeldung, Log-Zeilen, exit 1"""
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_BACKEND_RC=1, answers=[(Q_DIR, "")] + ENTER_ONLY)
    check(r.rc == 1, f"exit {r.rc}")
    r.has("[stub] backend log")
    r.lacks("Installation abgeschlossen", "Installation complete")


def install_port_down(c):
    """Backend laeuft, der Host-Port antwortet nicht: eigene Meldung"""
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_PORT_RC=7, answers=[(Q_DIR, "")] + ENTER_ONLY)
    r.has(c.t("der Port antwortet nicht", "the port does not respond"), "BIND_ADDR/HOST_PORT")
    r.lacks("Installation abgeschlossen", "Installation complete")


def install_start_fails(c):
    """docker compose up scheitert: Erklaerung statt stillem Abbruch"""
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_UP_RC=1, answers=[(Q_DIR, "")] + ENTER_ONLY)
    check(r.rc == 1, f"exit {r.rc}")
    r.has("BIND_ADDR/HOST_PORT", "docker compose up -d")


def install_root(c):
    """root: Rueckfrage mit Standard Nein, nach Ja laeuft die Installation"""
    ask = r"(Trotzdem als root|Install as root anyway).*: $"
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_UID=0, answers=[(ask, "")])
    check(r.rc == 1 and not (c.dir / "pdns-manager").exists(), "Enter muss abbrechen")
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_UID=0, answers=[(ask, "y"), (Q_DIR, "")] + ENTER_ONLY)
    check(r.rc == 0, f"exit {r.rc}")


def install_sudo(c):
    """Docker nur mit sudo: Start und angezeigte Befehle nutzen sudo"""
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_NEED_SUDO=1, answers=[(Q_DIR, "")] + ENTER_ONLY)
    check(r.rc == 0 and "docker[sudo] compose up -d" in r.log, "ohne sudo gestartet")
    r.has("sudo docker compose up -d", "sudo docker compose logs -f")


def install_no_git_or_compose(c):
    """git clone scheitert: Meldung von git; Compose-Plugin fehlt; Aufruf per Pipe"""
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], language=False, answers=[(Q_DIR, "")],
              GIT_CONFIG_KEY_0="url.file:///gibt/es/nicht.git.insteadOf")
    check(r.rc == 1 and "fatal" in r.out, "Grund von git fehlt")
    r = c.run(["bash", ROOT / "install.sh", "--lang", c.lang], STUB_NO_COMPOSE=1)
    check(r.rc == 1 and "docker-compose-plugin" in r.out, "Hinweis auf das Plugin fehlt")
    r = c.run(["bash", ROOT / "install.sh"], tty=False, language=False)
    check(r.rc == 1 and "raw.githubusercontent.com" in r.out, "Hinweis bei Aufruf per Pipe fehlt")


# --------------------------------------------------------------------------------------- update.sh

def update_normal(c):
    """Update: Sprache aus der .env, .env bleibt Byte fuer Byte gleich, Dump ohne Passwort im Aufruf"""
    old = OLD_ENV.format(lang=c.lang)
    d = c.project(tag="v9.0.0", env=old)
    foreign = c.dir / "fremd"
    git("init", "-q", str(foreign))
    r = c.run([d / "update.sh"], cwd=foreign, answers=[(Q_DUMP, "j")])
    check(r.rc == 0, f"exit {r.rc}")
    check((d / ".env").read_text() == old, ".env veraendert")
    check((d / "VERSION").read_text().strip() == "9.0.1", "Release nicht gewechselt")
    dumps = list(d.glob("backup_9.0.0_*.sql"))
    check(len(dumps) == 1 and stat.S_IMODE(dumps[0].stat().st_mode) == 0o600, "Dump fehlt oder ist lesbar")
    check("altes-root-pw" not in r.log and "eigene_db" in r.log, "Passwort im docker-Aufruf oder falsche Datenbank")
    check("compose build --no-cache backend" in r.log and "compose up -d" in r.log, "nicht gebaut")
    r.has(c.t("Das Panel ist auf allen Adressen", "The panel is reachable on all addresses"))
    r.lacks("English output")
    check([p.name for p in foreign.iterdir()] == [".git"], "im fremden Repo gearbeitet")


def update_symlink(c):
    """Projektordner per Symlink: der Ordnername (= Compose-Projekt, Volumes) bleibt der des Aufrufs"""
    d = c.project("stack-0815", tag="v9.0.0", env=OLD_ENV.format(lang=c.lang))
    link = c.dir / "pdns-manager"
    link.symlink_to(d)
    args = ["--no-backup", "--no-key-backup", "--skip-fetch"]
    for shell, want in ((f"cd {link} && ./update.sh", link), (f"{link}/update.sh", link), (f"cd {link} && {d}/update.sh", link),
                        (f"cd {d} && {link}/update.sh", d), (f"{d}/update.sh", d)):
        r = c.run(["bash", "-c", f"{shell} {' '.join(args)}"])
        check(r.rc == 0 and f"cwd={want}\n" in r.log, f"{shell}: Docker Compose lief nicht in {want}")
    (c.home / "panel-update").symlink_to(d / "update.sh")     # Symlink auf das Skript selbst
    r = c.run([c.home / "panel-update", *args])
    check(r.rc == 0 and f"cwd={d}\n" in r.log, "ueber einen Symlink auf update.sh")


def update_ctrl_c(c):
    """Strg-C vor dem Bauen: zurueck zum alten Release, kein halber Dump"""
    old = OLD_ENV.format(lang=c.lang)
    d = c.project("alt", tag="v2.4.1", env=old)
    r = c.run(["./update.sh"], cwd=d, answers=[(r"(Trotzdem fortfahren|Continue anyway).*: $", "\x03")])
    check(r.rc == 130 and (d / "VERSION").read_text().strip() == "2.4.1", "nicht zum alten Release zurueck")
    d = c.project(tag="v9.0.0", env=old)
    r = c.run(["./update.sh"], cwd=d, STUB_DUMP_HANG=1, answers=[(Q_DUMP, ""), (r"(Schreibe|Writing) backup_\S+ …\s+$", "\x03")])
    check(r.rc == 130 and "build" not in r.log and not list(d.glob("backup_*")), "halber Dump liegt noch da")
    check((d / "VERSION").read_text().strip() == "9.0.0", "nicht zum alten Release zurueck")


def update_key_backup(c):
    """Schluessel im Volume: Kopie ausserhalb des Stacks; "n" + Enter beantwortet nur eine Frage"""
    env = f"DEFAULT_LANGUAGE={c.lang}\nDB_ROOT_PASSWORD=x\nDB_PASSWORD=y\nBIND_ADDR=127.0.0.1\n"
    d = c.project(tag="v9.0.0", env=env)
    r = c.run(["./update.sh"], cwd=d, answers=[(Q_DUMP, "n"), (Q_KEY, "n")])
    check(r.rc == 0 and not list(d.glob("backup_*")) and not (c.home / ".pdnsmgr-keys").exists(), "Antworten vertauscht")
    r.lacks("BIND_ADDR")
    r = c.run(["./update.sh", "--no-backup", "--skip-fetch"], cwd=d, answers=[(Q_KEY, "")],
              STUB_UNREADABLE=2, STUB_MIGERR=1, STUB_NOTLOADED="ns1")
    keys = list((c.home / ".pdnsmgr-keys").glob("*.key"))
    check(len(keys) == 1 and stat.S_IMODE(keys[0].stat().st_mode) == 0o600, "Schluesselkopie fehlt")
    check("compose build backend" in r.log, "--skip-fetch ohne Versionswechsel baut mit Cache")


def update_major(c):
    """Major-Sprung: Warnbox in der Sprache der .env, Enter bricht ab und kehrt zum alten Release zurueck"""
    old = OLD_ENV.format(lang=c.lang)
    d = c.project(tag="v2.4.1", env=old)
    ask = r"(Trotzdem fortfahren|Continue anyway).*: $"
    r = c.run(["./update.sh"], cwd=d, answers=[(ask, "")])
    check(r.rc == 0 and (d / "VERSION").read_text().strip() == "2.4.1", "nicht zurueckgekehrt")
    check("build" not in r.log, "trotz Abbruch gebaut")
    r = c.run(["./update.sh"], cwd=d, answers=[(ask, "y"), (Q_DUMP, "")], STUB_MODE="plaintext_fallback")
    check(r.rc == 0 and (d / ".env").read_text() == old, "Update nach Bestaetigung")
    r.has("prepare-downgrade --yes", "2.4.1 → 9.0.1")


def update_dump_fails(c):
    """Dump scheitert: ohne Bestaetigung kein Update"""
    d = c.project(tag="v9.0.0", env=OLD_ENV.format(lang=c.lang))
    ask = r"(Ohne Backup fortfahren|Continue without a backup).*: $"
    for extra in ({"STUB_DUMP_RC": 91}, {"STUB_DUMP_RC": 90}, {"STUB_DUMP_RC": 2}, {"STUB_NO_DB": 1}):
        r = c.run(["./update.sh"], cwd=d, answers=[(Q_DUMP, ""), (ask, "")], **extra)
        check(r.rc == 1 and "build" not in r.log and not list(d.glob("backup_*")), f"{extra}: trotzdem weitergemacht")
        check((d / "VERSION").read_text().strip() == "9.0.0", "nicht zum alten Release zurueck")
    r = c.run(["./update.sh"], cwd=d, answers=[(Q_DUMP, ""), (ask, "y")], STUB_DUMP_RC=2)
    check(r.rc == 0 and "build" in r.log, "Bestaetigung ignoriert")


def update_options(c):
    """Unbekannter Schalter, --help, --lang, fehlende Sprache, Abbruch bei kaputtem Backend"""
    d = c.project(tag="v9.0.0", env="DB_ROOT_PASSWORD=x\nJWT_SECRET_KEY=x\n")
    r = c.run(["./update.sh", "--hlep", "--lang", c.lang], cwd=d)
    check(r.rc == 2 and r.log == "" and (d / "VERSION").read_text().strip() == "9.0.0", "unbekannter Schalter startet das Update")
    r = c.run(["./update.sh", "--help", f"--lang={c.lang}"], cwd=d)
    check(r.rc == 0 and "--backup-key-only" in r.out and r.log == "", "Hilfe")
    r = c.run(["./update.sh", "--no-backup", "--no-key-backup", "--lang", c.lang], cwd=d, STUB_BACKEND_RC=1)
    check(r.rc == 1, "kaputtes Backend muss exit 1 liefern")
    r.has("[stub] backend log")
    if c.lang == "de":  # ohne DEFAULT_LANGUAGE bleibt es deutsch, mit einer Zeile Hinweis auf --lang en
        r = c.run(["./update.sh", "--no-backup", "--no-key-backup"], cwd=d, locale="en_US.UTF-8")
        r.has("English output: ./update.sh --lang en", "App-Update erfolgreich")


def update_key_only_elsewhere(c):
    """--backup-key-only mit COMPOSE_FILE aus einem anderen Ordner (so ruft es upgrade-241-to-30.sh auf)"""
    d = c.project(tag="v9.0.0", env="SECRET_ENCRYPTION_KEY=steht-im-projektordner\n")
    other = c.dir / "anderswo"
    other.mkdir()
    (other / ".env").write_text("")
    r = c.run(["bash", d / "update.sh", "--backup-key-only", "--lang", c.lang], cwd=other, COMPOSE_FILE="/x/compose.e2e.yaml",
              COMPOSE_PROJECT_NAME="e2e", PDNSMGR_KEY_BACKUP_DIR=c.dir / "keys")
    check(r.rc == 0 and (c.dir / "keys" / "e2e-0123456789ab.key").exists(), "Kopie fehlt")


def update_not_git(c):
    """Kein Git-Ordner (Installation als Archiv): klare Meldung"""
    d = c.project(env=f"DEFAULT_LANGUAGE={c.lang}\n")
    r = c.run(["./update.sh"], cwd=d)
    check(r.rc == 1 and str(d) in r.out, "Meldung fehlt")


def update_from_301(c):
    """Update von 3.0.1: die alte update.sh laeuft mit der neuen compose.yaml zu Ende, .env bleibt"""
    try:
        old_script = git("-C", str(ROOT), "show", "v3.0.1:update.sh")
    except subprocess.CalledProcessError:
        print("      (Tag v3.0.1 fehlt in diesem Checkout: uebersprungen)")
        return
    d = c.project(tag="v9.0.0", env=OLD_ENV.format(lang=c.lang))
    (d / "update.sh").write_text(old_script)
    git("-C", str(d), "commit", "-qam", "alte update.sh")
    r = c.run(["./update.sh", "--no-backup"], cwd=d, language=False)
    check(r.rc == 0 and (d / "VERSION").read_text().strip() == "9.0.1", f"exit {r.rc}")
    check((d / ".env").read_text() == OLD_ENV.format(lang=c.lang), ".env veraendert")
    check((d / "update.sh").read_bytes() == (ROOT / "update.sh").read_bytes(), "neue update.sh nicht ausgecheckt")


def compose_contract(c):
    """compose.yaml: vertraeglich mit alten update.sh und bestehenden .env, Meldungen zweisprachig"""
    text = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    for need in ('"${BIND_ADDR:-0.0.0.0}:${HOST_PORT:-5380}:8000"', "@dns-manager-db:3306/", "          - dns-manager-db\n",
                 "container_name: dns-manager-db", "container_name: dns-manager-api"):
        check(need in text, f"compose.yaml: {need!r} fehlt")
    blocks = dict(re.findall(r"^(services|volumes|networks):\n((?:(?: .*|#.*)?\n)*)", text, re.M))
    names = {k: re.findall(r"^  ([a-z][\w-]*):", v, re.M) for k, v in blocks.items()}
    check(names == {"services": ["mariadb", "backend"], "volumes": ["mariadb_data", "backend_uploads", "backend_data"],
                    "networks": ["dns-manager-net"]}, f"Dienste/Volumes/Netze umbenannt: {names}")
    for var in ("DB_ROOT_PASSWORD", "DB_PASSWORD"):
        for msg in re.findall(r"\$\{%s:\?([^}]*)\}" % var, text):
            check("fehlt" in msg and "missing" in msg and "./setup.sh" in msg, f"Meldung nicht zweisprachig: {msg}")


CASES = [v for k, v in list(globals().items())
         if callable(v) and re.match(r"(setup|install|update|compose)_", k) and k != "compose_env"]


def main():
    ap = argparse.ArgumentParser(prog="installer-test.sh")
    ap.add_argument("--lang", choices=("de", "en"))
    ap.add_argument("--only", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    if args.list:
        for f in CASES:
            print(f"{f.__name__:28} {f.__doc__}")
        return 0
    langs = (args.lang,) if args.lang else ("de", "en")
    base = pathlib.Path(tempfile.mkdtemp(prefix="pdnsmgr-installer-test-")).resolve()
    failed = ran = 0
    start = time.time()
    try:
        origin = build_origin(base)
        for lang in langs:
            for func in CASES:
                if args.only not in func.__name__:
                    continue
                ran += 1
                case = Case(base / f"{func.__name__}-{lang}", lang, origin)
                error = None
                try:
                    func(case)
                except (Failure, KeyError, OSError, subprocess.SubprocessError) as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    failed += 1
                print(f"{'FAIL' if error else 'ok':5} {lang} {func.__name__:28} {func.__doc__}", flush=True)
                if error:
                    print("      " + error.replace("\n", "\n      "))
                if args.verbose or error:
                    print("      | " + case.transcript.replace("\n", "\n      | "))
    finally:
        if args.keep:
            print(f"Ordner: {base}")
        else:
            shutil.rmtree(base, ignore_errors=True)
    if not ran:
        print("Kein Fall passt zu --only", file=sys.stderr)
        return 2
    print(f"---\ninstaller-test: {ran} Faelle, {failed} FAIL ({time.time() - start:.0f} s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
