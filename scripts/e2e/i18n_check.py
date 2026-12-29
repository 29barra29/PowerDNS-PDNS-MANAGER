"""Regeln scripts-i18n und docs-i18n von static-checks.sh (nur Standardbibliothek).

Aufruf: i18n_check.py scripts|docs <repo-wurzel>
Ausgabe: eine Zeile je Fehler; bei docs ohne *.en.md eine Zeile "SKIP". Exit-Code 1 bei Fehlern.

scripts  install.sh, setup.sh und update.sh tragen denselben Sprachblock, jeder Text steht auf Deutsch und Englisch
         mit denselben Variablen, kein "read -n" (das liegen gebliebene Enter beantwortet sonst die naechste Frage).
docs     *.en.md hat dieselbe Gliederung, dieselben Befehle in Codebloecken (Kommentare ausgenommen), dieselben
         Variablen und Zeilen in Tabellen wie die deutsche Datei; relative Links und Anker zeigen auf etwas.
         Bereiche zwischen <!-- i18n-skip-start --> und <!-- i18n-skip-end --> (z. B. der Changelog) zaehlen nicht,
         eine Zeile mit <!-- i18n-ok --> darf deutsche Zeichen enthalten. Uebersetzungsfehler findet nur das Lesen.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[2]).resolve()
errors = []

SCRIPTS = ("install.sh", "setup.sh", "update.sh")
BLOCK = re.compile(r"^# >>> pdnsmgr-lang.*?^# <<< pdnsmgr-lang[^\n]*$", re.S | re.M)
# Funktionen mit zwei Texten hintereinander; bei "ask" steht der Variablenname davor
CALL = re.compile(r"(?:^|[\s;({|&!])(?P<name>say|t|c|ask_yn|ask|print_success|print_error|print_info|banner)"
                  r"(?P<var>[ \t]+[A-Za-z_]\w*)?[ \t]+(?=[\"'])", re.M)
GERMAN = re.compile(r"[äöüÄÖÜß„“]|\b(und|oder|nicht|kein|keine|wird|werden|bitte|schon|deine?|Datei|Ordner|Datenbank|Passwort|"
                    r"Einstellungen|Auswahl|Adresse|Sicherung|abgebrochen|gesetzt|fehlt|muss|muessen|warte)\b", re.I)
# Einsprachig englische Ausgabe erkennt man an solchen Woertern
ENGLISH = re.compile(r"\b(the|please|and|not|is|are|your?|this|failed|missing|already|cannot|password|folder)\b", re.I)
ASCII_UMLAUT = re.compile(r"\b\w*(fuer|ueber|koenn|schluessel|naechst|enthael|woerter|aender|moeglich|laeuft|pruef|loesch|"
                          r"waehl|zurueck|muess|verfueg)\w*", re.I)


def shell_words(text, pos):
    """Woerter ab pos bis zum Ende des Befehls; "$(...)" in Anfuehrungszeichen darf selbst welche enthalten."""
    words, cur, depth = [], None, 0
    while pos < len(text):
        ch = text[pos]
        if ch == "\\":
            if text[pos + 1:pos + 2] != "\n":
                cur = (cur or "") + text[pos:pos + 2]
            pos += 2
        elif ch == '"':
            start = pos = pos + 1
            depth = 0
            while depth or text[pos] != '"':
                if text[pos] == "\\":
                    pos += 1
                elif text.startswith("$(", pos):
                    depth += 1
                elif text[pos] == ")" and depth:
                    depth -= 1
                pos += 1
            cur = (cur or "") + text[start:pos]
            pos += 1
        elif ch == "'":
            end = text.index("'", pos + 1)
            cur = (cur or "") + text[pos + 1:end]
            pos = end + 1
        elif ch in " \t":
            if cur is not None:
                words.append(cur)
                cur = None
            pos += 1
        elif ch in "\n;)&|<>}":
            break
        else:
            cur = (cur or "") + ch
            pos += 1
    if cur is not None:
        words.append(cur)
    return words


def check_scripts():
    blocks = {}
    for name in SCRIPTS:
        text = (ROOT / name).read_text(encoding="utf-8")
        found = BLOCK.findall(text)
        if len(found) != 1:
            errors.append(f"{name}: Sprachblock 'pdnsmgr-lang' fehlt oder steht mehrfach da")
            continue
        blocks[name] = found[0]
        # Der Block wird durch Leerzeilen ersetzt, damit die Zeilennummern stimmen; Kommentare entfallen.
        body = text.replace(found[0], "\n" * found[0].count("\n"))
        body = re.sub(r"^[ \t]*#.*$", "", body, flags=re.M)
        calls = 0
        for m in CALL.finditer(body):
            if (m["name"] == "ask") != bool(m["var"]):
                continue
            where = f"{name}:{body.count(chr(10), 0, m.start('name')) + 1}"
            words = shell_words(body, m.end())
            calls += 1
            if len(words) < 2 or not words[0].strip() or not words[1].strip():
                errors.append(f"{where}: {m['name']} braucht den deutschen und den englischen Text: {words[:1]}")
                continue
            de, en = words[:2]
            var = re.compile(r"\$\{?([A-Za-z_]\w*)")
            if sorted(set(var.findall(de))) != sorted(set(var.findall(en))):
                errors.append(f"{where}: andere Variablen in Deutsch und Englisch: {de.strip()[:50]!r}")
            hit = GERMAN.search(en.replace("Start abgebrochen", ""))
            if hit:
                errors.append(f"{where}: deutscher Text ({hit[0]}) im englischen Teil: {en.strip()[:60]!r}")
            hit = ASCII_UMLAUT.search(re.sub(r"https?://\S+", "", de))
            if hit:
                errors.append(f"{where}: Umlaut umschrieben ({hit[0]}): {de.strip()[:60]!r}")
        if calls < 10:
            errors.append(f"{name}: nur {calls} zweisprachige Texte gefunden – Pruefung greift nicht mehr")
        for n, line in enumerate(body.splitlines(), 1):
            if re.search(r"\bread\b[^#|]*\s-\w*n\s*\d", line):
                errors.append(f"{name}:{n}: read -n (ask/ask_yn benutzen): {line.strip()[:70]}")
            text = re.sub(r"--[\w-]+|\$\{?\w+|https?://\S+", "", line)   # Schalter, Variablen, Adressen
            if re.match(r"\s*(echo|printf)\b", line) and (GERMAN.search(text) or ENGLISH.search(text)) \
                    and "static-ok: scripts-i18n" not in line:
                errors.append(f"{name}:{n}: einsprachige Ausgabe (say benutzen): {line.strip()[:70]}")
    if len(set(blocks.values())) > 1:
        errors.append("Sprachblock ist in " + ", ".join(blocks) + " nicht Zeichen fuer Zeichen gleich")
    # Wird auf andere Server kopiert, hat keine .env: nur englische Ausgabe
    hook = "scripts/certbot-dns-dnsmanager.sh"
    for n, line in enumerate((ROOT / hook).read_text(encoding="utf-8").splitlines(), 1):
        hit = re.match(r"\s*echo\b", line) and (GERMAN.search(line) or ASCII_UMLAUT.search(line))
        if hit:
            errors.append(f"{hook}:{n}: deutsche Ausgabe ({hit[0]}): {line.strip()[:70]}")


PAIRS = (("README.md", "README.en.md"), ("INSTALL.md", "INSTALL.en.md"), ("docs/PANEL-API.md", "docs/PANEL-API.en.md"))
MORE_DOCS = ("SECURITY.md", "CONTRIBUTING.md")
# Uebersetzte Platzhalter in Befehlen; <...> gilt immer als Platzhalter
PLACEHOLDERS = {
    "dein-sicheres-passwort": "your-secure-password", "dein-sicherer-api-key": "your-secure-api-key",
    "/pfad/zu/": "/path/to/", "mein-netz": "my-network", "DEFAULT_LANGUAGE=de": "DEFAULT_LANGUAGE=en",
}
CODE_LANGS = ("bash", "sh", "yaml", "nginx", "ini", "env", "json", "http")


class Doc:
    def __init__(self, path):
        self.path = path
        self.heads, self.anchors, self.code, self.vars, self.links, self.rows, self.german = [], set(), [], set(), [], 0, []
        fence, skip, seen = None, False, {}
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"<!-- *i18n-skip-start", line):
                skip = True
            m = re.match(r"\s*(```+|~~~+)\s*(\w*)", line)
            if m:
                fence = None if fence is not None else m[2].lower()
                continue
            if fence is not None:
                cmd = re.sub(r"(^|\s+)#.*$", "", line).strip()   # Kommentare duerfen uebersetzt sein
                if fence in CODE_LANGS and cmd and not skip:
                    self.code.append((n, re.sub(r"<[^<>]+>", "<>", cmd)))
                continue
            m = re.match(r"(#{1,6}) (.+)", line)
            if m:   # Anker gelten auch in uebersprungenen Bereichen (Links auf den Changelog)
                slug = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m[2]).replace("`", "").replace("*", "").strip().lower()
                slug = re.sub(r"[^\w\- ]", "", slug).replace(" ", "-")
                seen[slug] = seen.get(slug, -1) + 1
                self.anchors.add(slug if not seen[slug] else f"{slug}-{seen[slug]}")
            self.anchors.update(re.findall(r"<a (?:id|name)=\"([^\"]+)\"", line))
            self.links += [(n, u) for u in re.findall(r"\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)", line)]
            if skip:
                skip = not re.search(r"<!-- *i18n-skip-end", line)
                continue
            if m:
                self.heads.append((n, len(m[1]), m[2].strip()))
            m = re.match(r"\| *`([A-Z][A-Z0-9_]+)`", line)
            if m:
                self.vars.add(m[1])
            self.rows += line.startswith("|")
            plain = re.sub(r"`[^`]*`|\]\([^)]*\)|\[Deutsch\]|\*\*Deutsch\*\*", "", line)
            if "i18n-ok" not in line and re.search(r"[äöüÄÖÜß„]", plain):
                self.german.append(n)


def first_diff(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def show(items, i):
    return f"Zeile {items[i][0]}: {items[i][-1]!r}" if i < len(items) else "(Ende)"


def check_docs():
    docs, english = {}, 0
    for name in {n for p in PAIRS for n in p} | set(MORE_DOCS):
        if (ROOT / name).is_file():
            docs[name] = Doc(ROOT / name)
    for de_name, en_name in PAIRS:
        de, en = docs.get(de_name), docs.get(en_name)
        if en is None:
            continue
        english += 1
        if de is None:
            errors.append(f"{en_name}: deutsche Datei {de_name} fehlt")
            continue
        a, b = [h[1] for h in de.heads], [h[1] for h in en.heads]
        if a != b:
            i = first_diff(a, b)
            errors.append(f"{en_name}: Gliederung weicht ab – {de_name} {show(de.heads, i)} / {en_name} {show(en.heads, i)}")
        a, b = [c[1] for c in de.code], [c[1] for c in en.code]
        for german, engl in PLACEHOLDERS.items():
            a = [c.replace(german, engl) for c in a]
        if a != b:
            i = first_diff(a, b)
            errors.append(f"{en_name}: Befehle/Beispiele weichen ab – {de_name} {show(de.code, i)} / {en_name} {show(en.code, i)}")
        if de.vars != en.vars:
            errors.append(f"{en_name}: andere Variablen in den Tabellen: {', '.join(sorted(de.vars ^ en.vars))}")
        if de.rows != en.rows:
            errors.append(f"{en_name}: {en.rows} Tabellenzeilen statt {de.rows}")
        if en.german:
            errors.append(f"{en_name}: deutsche Zeichen in Zeile {', '.join(map(str, en.german[:10]))}")
        switch = {pathlib.Path(de_name).name}
        translated = {(ROOT / d).resolve() for d, e in PAIRS if e in docs}
        for n, url in en.links:
            target = (en.path.parent / url.split("#")[0]).resolve() if not re.match(r"\w+:|#", url) else None
            if target in translated and url not in switch:
                errors.append(f"{en_name}:{n}: Link auf die deutsche Datei statt auf die englische: {url}")
    for name, doc in sorted(docs.items()):
        for n, url in doc.links:
            if re.match(r"[a-z][a-z0-9+.-]*:|//", url, re.I):
                continue
            file, _, anchor = url.partition("#")
            target = (doc.path.parent / file).resolve() if file else doc.path
            if not target.exists():
                errors.append(f"{name}:{n}: Ziel fehlt: {url}")
            elif anchor and target.suffix == ".md":
                known = next((d for d in docs.values() if d.path.resolve() == target), None) or Doc(target)
                if anchor not in known.anchors:
                    errors.append(f"{name}:{n}: Anker fehlt: {url}")
    if not english and not errors:
        print("SKIP")


{"scripts": check_scripts, "docs": check_docs}[sys.argv[1]]()
if errors:
    print("\n".join(errors))
sys.exit(bool(errors))
