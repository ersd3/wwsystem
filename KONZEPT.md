# Konzept — Bauteile-Lagersystem ("Lager")

Stand: 2026-11-29 · Version 0.9.2 · Status: Phase 0.1, 0.2, 1, 2 und 3a (QR-Etiketten) umgesetzt, dazu Verwalten mit Papierkorb und für Automatisch ergänzen das Grundgerüst „Vorschlag“ (im Hintergrund) und die Hinweise der KI; von Lukas am Handy geprüft (Seiten, PDF öffnen, QR-Code lesen) und am PC (Umbenennen, Löschen) · Als Nächstes: Recherche mit echten Bauteilen nachschärfen (§6d) · Stand je Phase: §10

## 1. Ziel

Ein System zur Pflege einer großen Sammlung elektronischer Bauteile
(Widerstände, Kondensatoren, Transistoren/MOSFETs, ICs, …) mit:

- Suche nach Bauteil, Alias, Name, Tag, Kategorie
- Abruf von Datenblättern (PDF), CAD-Modellen, KiCad-Dateien
- Mengennachhaltung (ein/ausbuchen, Lagerfach)
- **offener, sichtbarer Ordnerstruktur** (Windows & Linux, im Explorer sichtbar)
- Server + Web-Client, CLI und später Smartphone (QR) — alle bedienen denselben Kern
- Bedien- und pflegebar durch AI-Agenten (CLI mit `--json`, REST, MCP)

### Prioritäten (von Lukas, 2026-11-12)

Das System ist in erster Linie für die **private Nutzung** gedacht.

1. **Datenblätter schnell finden und einlesen.** Das ist der Hauptzweck: Bauteil suchen,
   Datenblatt öffnen und lesen, ein neues Datenblatt schnell aufnehmen.
2. **Nutzung am Handy.** Sie wird direkt nach der Grundstruktur gebaut (als Web-Oberfläche, D8).
3. **Mengen eintragen.** Nachrangig. Das Feld `quantity` in der `part.yaml` bleibt und kann
   von Hand gepflegt werden; Buchungen mit Verlauf kommen erst spät (Phase 5).

## 2. Grundprinzipien

| # | Prinzip |
|---|---------|
| P1 | **Ordnerstruktur = Quelle der Wahrheit** für Dateien und Kategorie. Alles nutzbar ohne das Programm (Explorer, Backup, Kopieren, Verschieben). |
| P2 | **`part.yaml`** = Metadaten je Bauteil (Menge, Ort, Hersteller, Aliase, Tags). Mensch- und maschinenlesbar. |
| P3 | **SQLite = abgeleiteter Index + Buchhaltung** (Phase 0.2). Jederzeit aus den Ordnern neu aufbaubar (`lager index rebuild`); die DB ist nie die einzige Kopie der Daten. |
| P4 | **Ein Kern, mehrere Clients:** Die REST-API (OpenAPI) ist die Kerneschnittstelle. Web-UI, CLI, MCP-Server und Smartphone-App sind nur Clients davon. |
| P5 | **Beweglicher Root:** Der Lager-Pfad ist eine einzige Konfig-Eigenschaft (`lager_root` in `config.yaml`). Die Struktur wird automatisch erkannt und validiert. |
| P6 | **Nichts hardcodiert:** Kategorien, Dateitypen, Pfade — alles Daten/Konfiguration, anpassbar per CLI (also auch per AI-Agent). |
| P7 | **Standards:** SQLite, REST/OpenAPI, YAML, QR = normale URL, PDF, KiCad-Originalformate. |
| P8 | **Sprachneutrale Daten:** Datenbank und Dateien enthalten nichts Python-Spezifisches. Jedes Programm in jeder Sprache kann sie mit Standardwerkzeugen lesen und schreiben (Regeln in §8, D6). |

## 3. Ordnerstruktur (Vertrag)

```
<lager_root>/
├── categories.yaml          # Kategorien (Marker + Liste)
├── _vorlage/                # ignoriert vom Scanner (Unterstrich-/Punkt-Präfix)
│   └── part.yaml
├── _papierkorb/             # Gelöschtes, je Löschen ein Zeit-Ordner (§6b, D19, D22)
├── _entwuerfe/              # offene Vorschläge, je Vorschlag ein Zeit-Ordner (§6d, D26)
│   └── <Zeitpunkt>/
│       ├── draft.yaml       # vorgeschlagene Werte, jeder mit Herkunft
│       └── …                # gefundene Dateien (ab Schritt 2)
└── <kategorie>/             # Ebene 1 = Kategorie (Ordnername = id)
    └── <Unterkategorie>/    # optional, bis zu 3 Ebenen; Ordnername = Anzeigename
        └── <Bezeichnung>/   # Bauteil-Ordner, Name = Bezeichnung des Bauteils
            ├── part.yaml
            ├── datasheet.pdf   # (oder andere .pdf)
            ├── 3d/             # .step, .stp, .wrl, …
            ├── kicad/          # .kicad_mod, .kicad_sym, .kicad_pcb, …
            └── images/         # .png, .jpg
```

Namensregeln:

- Kategorie-`id`: `a-z 0-9 -` (Umlaute werden transliteriert: `Widerstände` → `widerstaende`)
- Bauteil-Bezeichnung (D17): bleibt so, wie sie eingegeben wurde, mit Groß- und Kleinbuchstaben,
  Leerzeichen und Umlauten, z. B. `IRLZ44N` oder `Arduino Mega 2560`. Erlaubt ist, was unter
  Windows und Linux ein Ordnername sein kann. Abgelehnt (nicht stillschweigend geändert) werden
  `< > : " / \ | ? *`, ein `_` oder `.` am Anfang, ein Punkt am Ende, Namen wie `CON` und mehr
  als 80 Zeichen. Nur überflüssige Leerzeichen fallen weg. Die Regeln stehen in `names.py`.
- Unterkategorie (D18): dieselben Regeln wie für die Bezeichnung; mehrere Ebenen mit `/`.
- Ordner mit Präfix `_` oder `.` werden vom Scanner ignoriert (intern/Reserve)
- Dateien werden automatisch nach Typ erkannt (Dateiendung) → keine manuelle Registrierung

## 4. Bewegbarer Root + Auto-Erkennung

`config.yaml` im Projektordner:

```yaml
lager_root: "lager"   # leer = Auto-Erkennung; relativ = zum Projektordner; absolut = direkt
```

**Jeder Rechner hat seine eigene `config.yaml` (D23).** Sie steht nicht in Git
(`.gitignore`). Eingecheckt ist die Vorlage `config.example.yaml` mit allen Einträgen und
Erklärungen. Fehlt die `config.yaml`, arbeitet das Programm mit Standardwerten (Lager-Ordner
über die Auto-Erkennung, also zuerst das Beispiel-Lager `lager/` im Projekt). Beim ersten
Speichern (`lager root set`, `lager init`, „Lager-Ordner ändern“, „Adresse merken“,
`lager qr url <adresse>`) legt das Programm sie als Kopie der Vorlage an; so bleiben die
Kommentare erhalten. Ein `git pull` kann die Einstellungen eines Rechners deshalb nie
überschreiben, und der spätere Server bekommt seine eigenen.

Auflösungsreihenfolge:

1. `lager_root` gesetzt und valid → wird verwendet (Quelle: `config`)
2. sonst Kandidaten: `<projekt>/lager/`, dann `~/lager/` (Quelle: `auto`)
3. Ein Kandidat ist **valid**, wenn er `categories.yaml` enthält (starker Marker)
   **oder** darunter `kategorie/<...>/part.yaml` existiert (Struktur passt)

Befehle: `lager init <pfad>`, `lager root set/unset/detect`, `lager status`.
Im Web steht der Lager-Ordner im Fußbereich der Startseite und lässt sich dort ändern (§7).

**Echte Daten gehören nicht in den Projektordner.** Das Repository auf GitHub ist öffentlich,
und der Ordner `lager/` im Projekt ist das Beispiel-Lager, das mit eingecheckt wird. Das
eigene Lager liegt deshalb außerhalb, zum Beispiel unter `D:\Lager`.

## 5. Kategorien (anlegbar, nicht fix)

`<lager_root>/categories.yaml`:

```yaml
categories:
  - id: mosfets
    label: "MOSFETs"
```

- Anlegen: `lager category add mosfets --label "MOSFETs"` → Eintrag + Ordner
- Das Programm kennt **keine** feste Kategorienliste; es liest nur diese Datei
- Dadurch kann auch ein AI-Agent Kategorien anlegen (gleiche CLI, später MCP-Tool)

### Unterkategorien (D18)

Eine Unterkategorie ist ein Ordner in einer Kategorie, der selbst kein Bauteil ist, zum
Beispiel `microcontroller/Shields/`. Es gibt dafür keine eigene Liste: Der Ordner ist die
Unterkategorie, und sein Name wird so angezeigt, wie er heißt.

- Anlegen: beim Anlegen oder Bearbeiten eines Bauteils im Feld „neue Unterkategorie“, in der
  CLI mit `lager part new … -s Shields` oder einfach als Ordner im Explorer.
- Auch eine leere Unterkategorie steht in der Auswahl (`lager category list`,
  `GET /api/v1/categories` → `subcategories`).
- Gibt es den Ordner schon in anderer Groß-/Kleinschreibung, wird der vorhandene genommen.
  So entstehen unter Linux nicht „Shields“ und „shields“ nebeneinander.
- Der Index führt die Unterkategorie je Bauteil im Feld `subcategory` (Pfad zwischen
  Kategorie und Bauteil); die Suche findet sie mit.

## 6. part.yaml (Schema v1)

```yaml
part: IRLZ44N
name: "MOSFET N-Kanal 55 V / 47 A, TO-220"
manufacturer: Infineon
aliases: [IRLZ44NTR]
quantity: 24
unit: Stk
location: "A-03-2"
tags: [n-kanal, 55v, to-220]
notes: ""
```

- `part` = Ordnername (kanonisch), in genau dieser Schreibweise
- Kategorie und Unterkategorie kommen aus dem Pfad → werden nicht doppelt gespeichert
- Nach einem Umbenennen steht die alte Bezeichnung in `aliases` (D20)
- `quantity` ist der Ist-Stand in `part.yaml`; jede Änderung erzeugt (ab Phase 5)
  zusätzlich einen Eintrag in der SQLite-Tabelle `movements` (historisch, mit Quelle)

## 6a. Such-Index (SQLite, Phase 0.2 — umgesetzt)

Der Index liegt unter `<lager_root>/.lager/parts.db` und wandert mit dem Lager. Er ist
abgeleitet: Die Ordner bleiben die Quelle der Wahrheit (P1, P3). Das Schema steht als
reines SQL in `src/lager/schema.sql` (D6).

| Tabelle | Inhalt |
|---|---|
| `categories` | Ordner der ersten Ebene; `label` und Reihenfolge aus `categories.yaml`; `listed` = 0, wenn der Ordner dort fehlt |
| `parts` | ein Bauteil je Ordner mit `part.yaml`: Bezeichnung, Kategorie, Unterkategorie, Pfad, Felder der `part.yaml`, Suchtext |
| `part_aliases`, `part_tags` | Aliase und Tags, je eine Zeile |
| `files` | Dateien im Bauteil-Ordner: Pfad, Art (`kind`), Endung, Größe, Änderungszeit |
| `meta` | `built_at` (letzter Aufbau), `generator` |

Regeln (D9):

- **Neuaufbau:** `lager index rebuild` leert alle Tabellen und füllt sie neu, in einer
  einzigen Transaktion. Schlägt er fehl, bleibt der alte Index erhalten. Beliebig oft ausführbar.
- **Fehler in den Ordnern brechen nicht ab:** Eine unlesbare `part.yaml`, ein Bauteil ohne
  Kategorie oder eine doppelte Bezeichnung erscheinen als Warnung im Ergebnis.
- **Dateiart nach Endung:** `datasheet` (pdf), `cad3d`, `kicad`, `image`, sonst `other`.
  Die Zuordnung ist in `config.yaml` unter `file_kinds` änderbar (P6).
- **Nicht im Index:** `part.yaml` selbst, Dateien und Ordner mit `.`-Präfix, `Thumbs.db`, `desktop.ini`.
- **Wann der Index aktuell ist:** nach jedem `rebuild`, nach jedem ändernden Befehl der CLI
  (`part new/edit/rename/move/remove/attach/detach`, `category add/remove`; falls schon ein
  Index existiert), nach jeder Änderung im Web und bei jedem Start des Servers. Wer Dateien im Explorer ändert, liest danach neu
  ein: `lager index rebuild` oder Knopf „Ordner neu einlesen“ im Web.
- **Nach einem Programm-Update:** Der Index merkt sich, welche Version ihn aufgebaut hat
  (`meta.generator`). Passt sie nicht zur laufenden Version, wird er beim ersten Zugriff
  von selbst neu aufgebaut.
- **IDs sind nicht stabil:** `parts.id` wird bei jedem Neuaufbau neu vergeben. Dauerhafte
  Verweise (später `movements`) nutzen `parts.rel_path`.

Suche (`lager part search`, `/api/v1/parts`, Web): Jeder Begriff muss vorkommen, Groß- und
Kleinschreibung sowie Umlaute spielen keine Rolle, Teilwörter zählen (`44n` findet `IRLZ44N`).
Durchsucht werden Bezeichnung, Name, Hersteller, Aliase, Tags, Kategorie, Unterkategorie,
Lagerfach und die Dateinamen im Bauteil-Ordner (`pdf` findet also alle Bauteile mit PDF).
Vorn stehen Treffer, deren Bezeichnung der ganzen Eingabe entspricht oder mit ihr beginnt
(`arduino mega`), danach die, die mit dem ersten Begriff beginnen.

**Suche nach Lagerfach (0.12.0, D38, Wunsch von Lukas vom 2026-12-23):** sehen, was an einem
bestimmten Platz liegt.

- **Ein Fach und alles darunter:** `A-03` zeigt die Bauteile in `A-03`, `A-03-1`, `A-03-2`,
  aber nicht in `A-031` (nach dem Namen muss ein Trennzeichen kommen). Groß/Klein und
  doppelte Leerzeichen sind egal. `-` steht für „ohne Lagerfach“.
- **Web:** In der Zeile der Kategorien führt „Fächer“ zur Seite `/faecher`: alle Fächer mit
  der Zahl und den ersten Namen ihrer Bauteile, sortiert wie beschriftet (A-2 vor A-10),
  dazu „Fach öffnen“ (frei eintippen) und „Bauteile ohne Lagerfach“. Ein Fach öffnet die
  Startseite mit `?fach=…`; dort bleiben Suchfeld und Kategorien im Fach, „Filter aufheben“
  führt zurück. Das Lagerfach auf der Bauteilseite ist ein Link dorthin. „QR-Etiketten für
  diese Auswahl“ gilt dann für genau diese Bauteile.
- **CLI:** `lager part search -l <Fach>`, `lager location list [Begriff]`. **API:**
  `GET /api/v1/parts?location=<Fach>`, `GET /api/v1/locations`. Die Antwort der Suche nennt
  das Fach im neuen Rahmenfeld `fach`.
- **Kein neues Feld, kein neues Schema:** Verglichen wird das Feld `location` der
  `part.yaml`, wie es ist. Fächer, die sich nur in Groß/Klein unterscheiden, zählen als
  eines (gezeigt wird die häufigste Schreibweise). Ein festes Schema für Fächer gibt es
  weiter nicht (offene Frage in HANDOVER.md §10).

## 6b. Bauteile und Dateien verwalten (Phase 1, erweitert in 0.6.0 und 0.7.0 — umgesetzt)

Drei Wege führen zum selben Ergebnis im Ordner: die CLI, die Web-Oberfläche und der Explorer.

| Aufgabe | CLI | Web |
|---|---|---|
| Bauteil anlegen | `lager part new "<Bezeichnung>" -c <kategorie> [-s <Unterkategorie>] …` | Knopf „+“ oben, Formular „Neues Bauteil“ |
| Kategorie anlegen | `lager category add <id> --label "…"` | im Formular „Neues Bauteil“, Feld „neue Kategorie“ |
| Unterkategorie anlegen | `-s <Name>` bei `part new` oder `part move` | Felder „Unterkategorie“ und „neue Unterkategorie“ beim Anlegen und Bearbeiten |
| Dateien hinzufügen | `lager part attach <Bezeichnung> <datei> …` (`--move` verschiebt) | Bauteilseite, „Dateien hinzufügen“: lädt gleich nach der Auswahl hoch, mit Fortschrittsbalken |
| Datei löschen | `lager part detach <Bezeichnung> <datei> …` | Bauteilseite, Knopf „✕“ neben der Datei |
| Datenblatt öffnen | `lager part open <Bezeichnung>` (`--file`, `--folder`) | Knopf „PDF“ in der Trefferliste |
| Angaben ändern | `lager part edit <Bezeichnung> --location B-07 …` | Bauteilseite, Knopf „Bearbeiten“ |
| Umbenennen | `lager part rename <alt> "<neu>"` | Bauteilseite, Knopf „Umbenennen“ (eigene Seite) |
| In andere Kategorie oder Unterkategorie | `lager part move <Bezeichnung> -c <kategorie> -s <Unterkategorie>` | Seite „Bearbeiten“, Felder „Kategorie“ und „Unterkategorie“ |
| Bauteil neu ergänzen lassen | `lager draft new --teil <Bezeichnung>`, dann `lager draft save <ID>` | Bauteilseite, Knopf „Neu ergänzen“; der Vorschlag wird geprüft und mit „Bauteil aktualisieren“ übernommen (§6d, D42) |
| Bauteil löschen | `lager part remove <Bezeichnung>` | Bauteilseite, Knopf „Löschen“, dann Rückfrage „Ja, löschen“ |
| Papierkorb ansehen | `lager trash list` | Link „Papierkorb“ unten auf der Startseite |
| Aus dem Papierkorb zurückholen | `lager trash restore <ID>` | Seite „Papierkorb“, Knopf „Wiederherstellen“ |
| Papierkorb im Explorer öffnen | `lager trash open` | Seite „Papierkorb“, Knopf „Im Explorer öffnen“ (nur am Server-PC) |

**Die Bauteilseite (D24)** zeigt unter der Bezeichnung drei gleich breite Knöpfe mit Symbol:
„Bearbeiten“, „Umbenennen“ und „Löschen“ (rot). Am Handy steht das Symbol über dem Wort, auf
breiten Bildschirmen daneben. Jeder Knopf führt auf eine eigene Seite: „Bearbeiten“ ändert die
Angaben und den Ort (Kategorie, Unterkategorie), „Umbenennen“ nur die Bezeichnung, „Löschen“
fragt nach und sagt, wohin das Bauteil kommt. Die Symbole sind eigene, einfache Zeichnungen
(`templates/_icons.html`), ohne zusätzliche Bibliothek.

Regeln:

- **Bezeichnung ist im ganzen Lager eindeutig (D11),** ohne Rücksicht auf Groß- und
  Kleinschreibung. Dieselbe Bezeichnung in zwei Kategorien wird abgelehnt, weil die Adresse
  `/p/<Bezeichnung>` und das QR-Etikett darauf zeigen.
- **Umbenennen und Verschieben (D20)** ändern den Ordner und die `part.yaml`; die Dateien
  ziehen mit. Die alte Bezeichnung kommt in die Aliase, und `/p/<alte Bezeichnung>` leitet
  auf die neue Seite weiter, solange nur ein Bauteil diesen Alias trägt. Ein schon gedrucktes
  QR-Etikett führt deshalb weiter zum Bauteil. Wechselt nur die Kategorie, landet das Bauteil
  direkt in der neuen Kategorie.
- **Löschen heißt in den Papierkorb (D19).** Ein gelöschtes Bauteil oder eine gelöschte Datei
  wird nach `<lager_root>/_papierkorb/<Zeitpunkt in UTC>/<derselbe Pfad wie im Lager>`
  verschoben und taucht in Suche und Index nicht mehr auf. Jedes Löschen bekommt einen eigenen
  Zeit-Ordner, auch zwei in derselben Sekunde (dann mit Nummer, `…Z-2`). Die `part.yaml`
  lässt sich nicht einzeln löschen. Ist eine Datei gerade geöffnet (etwa ein Datenblatt im
  PDF-Programm), lehnt Windows das Verschieben ab; das Programm meldet das und ändert nichts.
- **Der Papierkorb des Lagers ist nicht der Papierkorb von Windows.** Er ist ein Ordner im
  Lager. Damit man ihn findet, nennen ihn die Rückfrage vor dem Löschen und die Seite
  „Papierkorb“ mit vollem Pfad, und die Meldung nach dem Löschen verlinkt auf die Seite.
- **Zurückholen (D22):** Die Seite „Papierkorb“ (und `lager trash list`) zeigt je Eintrag
  Name, Art, alten Platz und Zeitpunkt. „Wiederherstellen“ bringt ein Bauteil in seine
  Kategorie und Unterkategorie zurück (eine fehlende Unterkategorie wird angelegt) und eine
  Datei in ihr Bauteil (bei gleichem Dateinamen mit Nummer, nichts wird überschrieben). Geht
  das nicht, steht der Grund am Eintrag, und es gibt keinen Knopf: Die Bezeichnung ist
  inzwischen wieder vergeben, am alten Platz liegt schon ein Ordner, die Kategorie fehlt, oder
  das Bauteil einer Datei gibt es an seinem alten Platz nicht mehr.
- **Endgültig gelöscht wird nur im Explorer.** Dort landet es dann im Papierkorb von Windows.
  Im Programm gibt es dafür bewusst keinen Knopf.
- **Hochladen im Web:** Mehrere Dateien auf einmal sind möglich. Mit JavaScript startet das
  Hochladen gleich nach der Auswahl im Dateifenster, ein Balken zeigt den Fortschritt, danach
  meldet die Seite, was hochgeladen wurde. Ohne JavaScript bleibt der Knopf „Hochladen“.
- **Dateien werden nach Art einsortiert (D12):** PDFs und unbekannte Arten direkt in den
  Bauteil-Ordner, 3D-Modelle nach `3d/`, KiCad-Dateien nach `kicad/`, Bilder nach `images/`.
- **Nichts wird überschrieben:** Gibt es den Dateinamen schon, bekommt die neue Datei eine
  Nummer (`datasheet-2.pdf`).
- **Dateinamen werden bereinigt:** Pfadanteile und unter Windows verbotene Zeichen fallen weg.
  `part.yaml` lässt sich nicht hochladen. Ein Upload ist auf 200 MB je Datei begrenzt.
- **Vorhandener Ordner wird übernommen:** Liegt schon ein Ordner mit PDFs, aber ohne
  `part.yaml` vor, legt „Bauteil anlegen“ nur die `part.yaml` dazu.

## 6c. QR-Etiketten (Phase 3a — umgesetzt)

Ein Etikett je Bauteil, für die Stelle im Regal, an der das Bauteil liegt. Der QR-Code
enthält nur die Adresse der Bauteilseite: `<Adresse des Servers>/p/<Bezeichnung>`. Die
normale Kamera-App des Handys öffnet sie; eine eigene App ist nicht nötig (D8).

- **Drucken (D15):** Die Seite `/etiketten` zeigt die Etiketten als A4-Seiten und druckt über
  den Browser auf normales Papier; ausgeschnitten wird an den gestrichelten Linien. Größen:
  Mini 25 × 15 mm, Klein 38 × 21 mm (Standard, 65 je Seite), Mittel 50 × 25 mm, Groß
  70 × 37 mm oder eigene Maße. Im Druckdialog gilt: A4, Skalierung 100 %.
- **Auswahl:** alle Bauteile, eine Suche, eine Kategorie (Link „QR-Etiketten für diese
  Auswahl“ unter der Trefferliste) oder ein einzelnes Bauteil (Link „Etikett drucken“ auf
  der Bauteilseite). Beschreibung und Lagerfach lassen sich weglassen.
- **Text auf dem Etikett:** Die Bezeichnung steht so groß wie möglich und bricht bei Bedarf
  auf zwei oder drei Zeilen um, bei Bezeichnungen mit Leerzeichen nur an den Leerzeichen.
  Passt sie trotzdem nicht, weist die Seite darauf hin.
- **Lesbarkeit:** Fehlerkorrektur M, Ruhezone 2 Punkte auf dem Etikett (4 in einzelnen
  Bildern). Werden die Punkte kleiner als 0,4 mm, warnt die Seite.
- **Adresse im Code (D16):** Sie steht in `config.yaml` unter `server.public_url` und wird
  auf der Seite `/etiketten` („Adresse merken“, nur am Server-PC) oder mit `lager qr url`
  gesetzt. Ein Name statt einer IP hält die Etiketten gültig, wenn sich die IP ändert. Viele
  Router lösen den Gerätenamen von selbst auf (FRITZ!Box: `<gerätename>.fritz.box`). Ist noch
  nichts gespeichert, schlägt das Programm einen solchen Namen vor, aber nur wenn er sich
  wirklich auf diesen PC auflösen lässt; sonst die IP. Vor dem Druck prüft die Seite die
  Adresse und warnt bei `localhost`, einer festen IP, `.local`, einem Kurznamen ohne Punkt
  oder einem Namen, der sich nicht oder auf ein anderes Gerät auflöst.
- **Dauerhaft gültig:** Wer das Gerät im Router nach dem Dienst benennt (z. B. `lager`, also
  `lager.fritz.box`), kann den Server später auf einen anderen Rechner umziehen, ohne neu zu
  drucken. Umbenannte Bauteile bleiben über ihren Alias erreichbar (D20).
- **Auf der Bauteilseite** steht derselbe QR-Code zum Aufklappen, etwa um ihn vom Bildschirm
  mit dem Handy zu lesen.
- **CLI:** `lager qr url [ADRESSE]` zeigt oder speichert die Adresse (mit Vorschlag und
  Hinweisen), `lager qr make <Bezeichnung> … [--format svg|png] [--out ORDNER]` schreibt
  einzelne QR-Bilder, z. B. für die App eines Etikettendruckers.
- **Technik:** Der Kern steht in `labels.py` (Paket `segno` für den QR-Code, sonst nur
  Rechnen in Millimetern). Das Druckbild ist HTML mit festen mm-Maßen; ein PDF wird nicht
  erzeugt, der Browser kann aber als PDF drucken.

## 6d. Automatisch ergänzen (D25; Schritte 1, 2 (Mouser), 3, 5 und 6 umgesetzt in 0.8.0 bis 0.11.0)

Von Lukas am 2026-11-26 bestätigter Plan. Umgesetzt sind der Probelauf (Schritt 0, Ergebnisse
unten), das Grundgerüst „Vorschlag“ (Schritt 1), Mouser als erste Händler-Schnittstelle
(Schritt 2, 0.10.0), die Hinweise der KI (Schritt 3) mit Modellauswahl, die Recherche im Netz
über SearXNG (Schritt 5), das Vorausfüllen durch die KI und das Foto als Eingabe (Schritt 6,
0.11.0), siehe „Stand“. Lukas möchte sich nicht auf einen Händler verlassen; DigiKey kommt
später (er bekommt gerade keinen Schlüssel).

**Ziel.** Beim Anlegen eines Bauteils gibt Lukas einen Namen, ein Foto oder einen Screenshot
(z. B. einer Shop-Seite) ein und wählt „Automatisch ergänzen“. Das Programm sucht Datenblatt,
Kennwerte, KiCad-Dateien und 3D-Modell und legt daraus einen Vorschlag an. Lukas prüft und
speichert. Dieselbe Funktion soll später ein KI-Assistent anstoßen können.

**Grundsätze**

1. **Vorschlag statt Eintrag.** Ein Entwurf liegt im Lager unter `_entwuerfe/` (vom Scanner
   ignoriert). Ein Bauteil entsteht erst durch „Speichern“ von Lukas, egal wer gesucht hat.
2. **Jeder Wert mit Herkunft:** Schnittstelle, Quelle (Link und wörtliche Textstelle),
   „Vorschlag der KI“ (seit D34) oder leer.
3. **Die Schnittstelle liefert die Daten.** Die KI macht aus der Eingabe Suchbegriffe und
   recherchiert, was keine Schnittstelle kennt; der Originalbegriff wird immer mitgesucht.
4. **Belegprüfung ohne KI.** Ein von der KI aus einer Quelle gelesener Wert gilt als belegt
   nur, wenn die genannte Textstelle in der geladenen Quelle wirklich vorkommt.
4a. **Vorausfüllen durch die KI (D34, Lukas, 2026-11-29).** Die KI darf Bezeichnung,
   Kategorie, Unterkategorie, Beschreibung, Hersteller und Aliase vorausfüllen. Diese Werte
   tragen die Herkunft „Vorschlag der KI, ohne Beleg – bitte prüfen“ (Warnfarbe). Auch hier
   gilt „Nichts erfinden“: Was die KI nicht sicher weiß, bleibt leer. Belegte Werte und Werte
   von Schnittstellen haben Vorrang und werden nie überschrieben; nur die Bezeichnung aus der
   Eingabe darf die KI ersetzen (die Eingabe kommt dann zu den Aliasen).
4b. **Notizen: einzige Ausnahme von „Nichts erfinden“ (Lukas, 2026-11-29).** In das Feld
   *Notizen* schreibt die KI frei formulierte technische Daten, Funktionsweise und weitere
   relevante Angaben, die in kein anderes Feld passen, bevorzugt aus dem Text des
   Datenblatts, sonst aus ihrem Wissen. Die Notizen beginnen mit „KI-Zusammenfassung, ohne
   Gewähr:“; dieser Vermerk bleibt auch nach dem Speichern in der `part.yaml` stehen, bis
   Lukas ihn entfernt.
5. **Lokal.** Das Modell läuft über LM Studio auf Lukas' PC (zuerst Muse Glimmer). Aus dem Haus
   gehen nur Suchbegriffe an Händler-Schnittstellen und Suchanfragen ans Web.
6. **Nichts in fremden Namen.** Shop-Seiten (Amazon, AliExpress) werden nicht automatisch
   abgerufen; sie sperren das. Eingabe ist ein Screenshot oder der kopierte Text. Formulare mit
   Lukas' Daten (Modell-Anfrage bei SamacSys) schickt Lukas selbst ab.

**Ablauf eines Vorschlags**

| Stufe | Was passiert | Herkunft im Vorschlag |
|---|---|---|
| 0 | Nur bei Fotos: Die KI liest die Beschriftung und bildet daraus die Eingabe | „aus dem Foto gelesen“ |
| 1 | Eingabe aufräumen (Leerzeichen, Groß/Klein), ohne KI | – |
| 2 | KI bildet Suchbegriffe und ordnet ein: Händlerteil, Modul/No-Name oder generisch (nur ein Wert, z. B. 10 kΩ) | Suchbegriffe sichtbar |
| 3 | Mouser: genau ein Teil mit der eingegebenen Bestellnummer wird übernommen; sonst eine Auswahlliste (Bestellnummer, Hersteller, Beschreibung) zum Antippen; findet Mouser nichts, füllt Stufe 5 die Lücken | „von Mouser“ |
| 4 | KiCad und 3D: KiCad-Bibliothek über das Gehäuse, sonst Modell von Mouser/SamacSys; fehlt es, Knopf „Modell anfragen“ (Lukas schickt ab), am Bauteil „angefragt am …“, das gelieferte ZIP wird beim Hochladen einsortiert | „Bibliothek“ / „SamacSys“ |
| 5 | KI-Recherche nur für die Lücken: Websuche, Seite und PDF lesen, Bild ansehen; Belegprüfung; Fortschrittsseite mit jedem Schritt und Stopp-Knopf | „Quelle“ mit Link |
| 6 | Seite „Vorschlag prüfen“: jeder Wert mit Herkunft, Dateien zum Ansehen, „Speichern“ legt das Bauteil an | – |

**Umsetzung in dieser Reihenfolge**

0. Probelauf ohne Bauen: Mouser mit echten, auch ungenauen Eingaben; Tempo und Güte der
   lokalen Modelle (`tools/probelauf.py`). Modelle getestet; Mouser wartet auf den Schlüssel.
1. Grundgerüst „Vorschlag“: Entwürfe, Seite „Vorschlag prüfen“, Speichern. Eingabe: Name.
   **Umgesetzt in 0.8.0**, siehe „Stand“.
2. Händler anbinden (zuerst Mouser, später mehrere Quellen, siehe „Datenquellen“): Suche,
   Auswahlliste, Datenblatt laden. **Mouser umgesetzt in 0.10.0**, siehe „Stand: Mouser“.
   Kennwerte als eigene Felder gibt es nicht (die `part.yaml` hat keine); DigiKey später.
3. Suchbegriffe durch die KI (Stufe 2). **Umgesetzt in 0.9.0**, siehe „Stand“.
4. KiCad und 3D (Stufe 4).
5. KI-Recherche für die Lücken mit Belegprüfung und Fortschrittsseite (Stufe 5). **Erste
   Fassung in 0.9.0** (SearXNG, Datenblatt laden, Hersteller und Beschreibung mit Beleg,
   Fortschritt und Abbrechen); seit 0.9.1 liest sie das Datenblatt, siehe „Stand“.
6. Foto und Screenshot als Eingabe; am Handy über die Kamera (Dateifeld, geht ohne HTTPS).
   **Umgesetzt in 0.11.0**, siehe „Stand: Foto als Eingabe“. Offen: der Barcode auf der
   Händlertüte.
7. MCP-Server (bisher Phase 4), damit LM Studio Bionic und spätere Assistenten dieselben
   Funktionen nutzen. Auch dann gilt: Gespeichert wird nur durch Lukas.

**Stand: Grundgerüst „Vorschlag“ (Schritt 1, 0.8.0, D26)**

- **Ablauf (im Hintergrund, Wunsch von Lukas vom 2026-11-27):** Auf „Neues Bauteil“ (`/neu`)
  steht oben der Kasten „Automatisch ergänzen“: Name, Bestellnummer oder Suchbegriff eingeben,
  „Vorschlag erstellen“. Die Seite kommt sofort zurück, mit leerem Feld und Fokus darauf: Viele
  Bauteile lassen sich hintereinander eingeben. Ein Arbeiter im Server bereitet die Vorschläge
  einen nach dem anderen vor (Stand „wartet“ → „in Arbeit“ → „bereit zum Prüfen“, oder
  „Fehler beim Vorbereiten“). Die Liste „Vorschläge“ auf `/neu` zeigt den Stand und lädt sich
  nach, solange einer offen ist; am Plus oben steht die Zahl der fertigen Vorschläge, im
  Fußbereich ein Link.
- **Prüfen:** Ein fertiger Vorschlag öffnet die Seite „Vorschlag prüfen“ (`/vorschlag/<ID>`)
  mit denselben Feldern wie „Von Hand anlegen“, vorbelegt mit dem Vorschlag. Unter jedem
  vorgeschlagenen Wert steht seine Herkunft („aus deiner Eingabe“, später „von Mouser“ oder
  „aus einer Quelle im Netz“ mit Link und Beleg). Ändert Lukas einen Wert, verschwindet die
  Herkunft dort. „Bauteil anlegen“ legt das Bauteil an, räumt gefundene Dateien hinein,
  entfernt den Vorschlag und führt auf die Startseite („… ist angelegt“, Link zum Bauteil;
  die Zahl am Plus zeigt, wie viele Vorschläge noch bereitliegen).
  „Vorschlag verwerfen“ schiebt ihn in den Papierkorb; von dort lässt er sich zurückholen.
  Solange ein Vorschlag nicht fertig ist, zeigt die Seite nur den Stand und lädt sich alle drei
  Sekunden neu; speichern geht dann nicht. Nach einem Fehler lässt er sich von Hand ergänzen.
- **Arbeiter** (`server/worker.py`): ein Thread je Server, gestartet und beendet mit dem
  Server. Ein neuer Vorschlag weckt ihn; zusätzlich schaut er alle 30 Sekunden nach (nach einem
  Neustart, oder wenn ein anderes Programm einen Vorschlag angelegt hat). Eine Sperrdatei
  `.in-arbeit` im Ordner des Vorschlags verhindert, dass zwei Prozesse ihn zugleich
  bearbeiten; ist sie älter als 30 Minuten, gilt die Bearbeitung als abgebrochen und beginnt
  neu. Die Stufen sind eine Liste (`drafts.STAGES`): Foto, Eingabe, KI (Suchbegriffe),
  Mouser, Recherche, KI (Vorausfüllen); KiCad kommt dort dazu.
  Die CLI (`lager draft new`) bereitet sofort vor und wartet darauf.
- **Stufe 1 schlägt die Bezeichnung aus der Eingabe vor** (nur Leerzeichen aufgeräumt); die
  späteren Stufen ersetzen und ergänzen sie (siehe die folgenden „Stand“-Abschnitte).
- **Datei `draft.yaml`** (Schema 1, sprachneutral, Beispiel):

  ```yaml
  schema: 1
  id: 20261127T091500Z          # Name des Ordners, Zeitpunkt in UTC
  created: '2026-11-27T09:15:00Z'
  updated: '2026-11-27T09:15:01Z'
  status: ready                  # queued | running | ready | failed
  error: ''                      # Grund bei failed
  input: irlz44 mosfet to220     # was eingegeben wurde; bei Fotos der gelesene Suchbegriff
  location: A-03-2               # Lagerfach, wenn Lukas es gleich mitgegeben hat (ab 0.13.0, D39)
  skip: [mouser]                 # nur nach „Erneut vorbereiten ohne Mouser“: ausgelassene Stufen
  fields:                        # part, category, subcategory, name, manufacturer, aliases, tags, notes
    part:
      value: irlz44 mosfet to220
      source: {kind: input}      # input | api | library | web | ai | photo, dazu name, url, quote
    name:
      value: ''
      source: {}                 # leerer Wert: keine Herkunft
  files: []                      # [{path, source}] für Dateien im Ordner des Vorschlags
  photo:                         # nur bei Fotos als Eingabe (ab 0.11.0, D36)
    files: [images/foto-1.jpg]   # Fotos im Ordner des Vorschlags
    read: [IRLZ44N, IOR 543P]    # was die KI gelesen hat, wörtlich
    term: IRLZ44N                # Suchbegriff daraus; leer, wenn nichts zu erkennen war
    seen: Transistor im TO-220-Gehäuse
    confidence: high             # high | medium | low
    note: ''                     # z. B. „Auf den Fotos war keine Bezeichnung zu erkennen …“
  ai:                            # Hinweise der KI ohne Beleg (ab 0.9.0, D30); füllen keine Felder
    model: meta/muse-glimmer
    search_terms: [IRLZ44N, IRLZ44 TO-220]
    kind: part                   # part | module | generic
    main_chips: []
    manufacturer: International Rectifier
    package: TO-220
    description: N-Kanal-MOSFET
    confidence: high             # high | medium | low (Selbsteinschätzung)
    note: ''                     # z. B. „Die KI ist nicht eingerichtet …“
  mouser:                        # Suche bei Mouser (ab 0.10.0, D35)
    terms: [irlz44 mosfet to220, irlz44, to220, IRLZ44N]   # womit genau gesucht wurde
    match: choice                # exact = übernommen | choice = Auswahlliste | chosen = von Lukas gewählt | none
    selected: ''                 # Mouser-Nummer des übernommenen Treffers
    candidates: [{number: IRLZ44NPBF, mouser_number: 942-IRLZ44NPBF, manufacturer: Infineon Technologies,
                  description: …, category: MOSFETs, url: …, datasheet_url: …, exact: true}]
    total: 82                    # Treffer der Stichwortsuche insgesamt
    datasheet: null              # {url, file}, wenn das Datenblatt von Mouser geladen wurde
    image: null                  # {url, file}, wenn das Produktbild geladen wurde (ab 0.14.0, D40)
    note: ''                     # z. B. „Mouser ist nicht eingerichtet …“
  research:                      # Recherche im Netz (ab 0.9.0, D32)
    queries: [IRLZ44N datasheet, irlz44 mosfet to220]
    hits: [{url: …, title: …}]   # Suchtreffer von SearXNG
    datasheet: {url: …, file: irlz44npbf.pdf}   # geladenes PDF im Ordner des Vorschlags
    read: [{url: …, title: …, accepted: [manufacturer]}]
    rejected: [{field: name, value: …, url: …, reason: Textstelle steht nicht auf der Seite}]
    note: ''
  log: [{at: …, text: Lade Muse Glimmer (65 % auf der Grafikkarte) …}]   # Fortschritt
  ```

  Menge und Lagerfach stehen bewusst nicht darin: Die trägt nur Lukas ein. Beim Lesen wird
  bereinigt: unbekannte Herkunftsarten zählen nicht, ein Link wird nur bei `http(s)` zum Link.
- **Zugänge:** Seite (siehe oben), CLI `lager draft new | list | show | pick | retry | save |
  discard` und API `GET/POST /api/v1/drafts`, `POST /api/v1/drafts/photo`,
  `GET/DELETE /api/v1/drafts/{id}`, `POST /api/v1/drafts/{id}/mouser` (Treffer übernehmen),
  `POST /api/v1/drafts/{id}/retry` (anderer Suchbegriff), `POST /api/v1/drafts/{id}/restart`
  (von vorn, wahlweise ohne Mouser). Speichern gibt es nur auf der
  Seite und in der CLI, bewusst nicht über die API (Grundsatz 1, D26).
- **Weiter offen:** ob die Herkunft beim gespeicherten Bauteil erhalten bleibt (z. B.
  Datenblatt-Link und Händler-Nummer in der `part.yaml`). Heute verschwindet `draft.yaml` beim
  Speichern.

**Stand: Mouser (Schritt 2, 0.10.0, D35, Auftrag von Lukas vom 2026-12-23)**

- **Wo:** `mouser.py`, Stufe nach den Suchbegriffen der KI und vor der Recherche. Schlüssel
  aus `mouser.api_key` in der lokalen `config.yaml`; ohne Schlüssel wird Mouser mit einem
  Hinweis übersprungen. Die Seite „KI und Websuche“ zeigt nur, ob ein Schlüssel eingetragen
  ist; ansehen oder ändern lässt er sich dort nicht.
- **Genauer Treffer:** Gesucht wird die genaue Bestellnummer mit der Eingabe und mit ihren
  Wörtern, die wie eine Bestellnummer aussehen (mit Ziffer, ab 4 Zeichen; `NE555P dip8` →
  `NE555P`). Hat genau ein Teil diese Nummer, wird es übernommen: Bezeichnung, Hersteller und
  Beschreibung mit der Herkunft „von Mouser“ und Link zur Produktseite, dazu das Datenblatt
  (PDF von Mouser in den Vorschlag, Herkunft „von Mouser“). Dasselbe Teil in anderer
  Verpackung zählt einmal. Die bisherige Bezeichnung bleibt als Alias.
- **Ein Suchbegriff der KI wählt nie von selbst.** Passt die Bestellnummer nur zu einem
  Suchbegriff der KI (Eingabe `irlz44n`, KI nennt `IRLZ44NPBF`), steht das Teil oben in der
  Auswahlliste („Bestellnummer passt genau“), übernommen wird es erst durch Antippen. Grund:
  Die KI könnte eine andere Variante genannt haben (anderes Gehäuse), und „von Mouser“ sähe
  dann verlässlicher aus, als es ist. Das weicht bewusst von der Folgerung vom 2026-12-04 ab
  („genaue Suche mit den Suchbegriffen der KI“ wählt vor) und lässt sich leicht umstellen.
- **Auswahlliste:** genaue Treffer zu Suchbegriffen der KI, dahinter Treffer der
  Stichwortsuche (bis 8). Weil die Stichwortsuche unscharf ist, bleiben nur Treffer, in deren
  Bestellnummer oder Beschreibung ein Suchbegriff als Ganzes vorkommt: `bc525` findet so
  weder das Relais 3SBC5251K1 noch das Kabel TOBC5-25-BLK. Auch nach einem genauen Treffer
  stehen ähnliche Teile darunter, falls ein anderes gemeint war (`irlz44` ist bei Mouser
  genau ein altes Teil von Vishay; darunter stehen IRLZ44NPBF und die anderen).
- **Übernehmen:** „Übernehmen“ auf der Seite „Vorschlag prüfen“, `lager draft pick <ID>
  <Nummer>` oder `POST /api/v1/drafts/{id}/mouser`. Bezeichnung, Hersteller und Beschreibung
  kommen dann von Mouser (auch über Werte der KI oder der Recherche hinweg: Lukas hat das
  Teil bestimmt); das Datenblatt wird geladen, wenn der Vorschlag noch kein PDF hat. Die
  Liste bleibt stehen, umentscheiden geht. Gespeichert wird damit nichts.
- **Module, No-Name-Ware, Standardbauteile** (Einordnung der KI): nur die genaue Suche mit
  der Eingabe. Mouser führt sie meist nicht und lieferte sonst fremde Treffer (HW-130:
  Steckverbinder). Sie gehen an die Recherche.
- **Zusammenspiel:** Die Recherche füllt nur die Lücken. Hat Mouser Hersteller, Beschreibung
  und Datenblatt geliefert, entfällt sie ganz; fehlt nur das Datenblatt, sucht sie es und
  liest nichts. Die KI überschreibt Werte von Mouser nicht und erfährt beim Vorausfüllen, was
  von Mouser kommt (auch die Kategorie dort, als Hilfe für die Kategorie im Lager).
- **Fehler halten nichts auf:** Ist Mouser nicht erreichbar, lehnt es den Schlüssel ab oder
  meldet zu viele Anfragen, steht das als Hinweis im Vorschlag; die übrigen Stufen laufen
  weiter. Eine abgebrochene Verbindung wird einmal wiederholt. Der Schlüssel steht in der
  Adresse der Anfrage; deshalb nennt keine Fehlermeldung die Adresse.
- **Aufwand:** je Vorschlag 2 bis 6 Anfragen (Grenze von Mouser: 30 je Minute, 1000 am Tag).
- **Bewusst nicht dabei:** Bilder in der Auswahlliste (das Handy müsste sie bei Mouser
  abrufen; der Link „Seite bei Mouser“ zeigt sie), Preise und Bestand (ändern sich laufend),
  Kennwerte als Felder. Seit 0.14.0 wird das Produktbild eines übernommenen Treffers als
  Bauteilbild geladen (siehe „Stand: Bauteilbild“).
- **Nebenbei:** Ein PDF, dessen Text nur aus Zeichennamen besteht („/G72/G69 …“, beim
  Datenblatt des IRLZ44N von Mouser gesehen), zählt als nicht lesbar; die Warnungen von
  `pypdf` zu Schriften sind abgeschaltet.
- **Echter Lauf am 2026-12-23:** siehe „Mouser“ am Ende dieses Abschnitts.

**Stand: Hinweise der KI (Schritt 3, 0.9.0, D30)**

- **Was passiert:** Nach Stufe 1 fragt der Arbeiter das Sprachmodell in LM Studio
  (`assist.py`, Prompt und Schema aus dem Probelauf). Es bildet Suchbegriffe und ordnet ein:
  Händlerteil, Modul/No-Name oder Standardbauteil, dazu Chips darauf, vermuteter Hersteller,
  Gehäuse, Beschreibung und seine Selbsteinschätzung. Platzhalter wie „unbekannt“ werden leer.
- **Nur Hinweise, keine Werte:** Die Antwort steht in `draft.yaml` im Abschnitt `ai` und auf
  der Seite „Vorschlag prüfen“ im gestrichelten Kasten „Hinweise der KI“, ausdrücklich ohne
  Beleg. Die Felder bleiben leer. Ein Knopf übernimmt einen Suchbegriff als Bezeichnung oder
  Beschreibung bzw. Hersteller in das Feld; das ist dann Lukas' Entscheidung (Grundsätze 3, 4).
- **Ohne KI:** Ist `llm` in der `config.yaml` nicht eingerichtet, steht dort nur ein Hinweis;
  der Vorschlag ist trotzdem fertig. Ist LM Studio nicht erreichbar, bekommt der Vorschlag den
  Stand „Fehler beim Vorbereiten“ mit dem Grund; er lässt sich von Hand ergänzen oder mit
  „Erneut vorbereiten“ (Seite) bzw. `lager draft prepare <ID>` (CLI) noch einmal vorbereiten.
- **Echter Lauf am 2026-11-27** (Wegwerf-Lager, `tools/demo_server.py --ki`, Lukas' PC, auf
  dem andere Programme schon 2,3 GB Grafikspeicher belegten), je Bauteil:

  | Modell, Ladeweise | Zeit je Bauteil | Tokens/s |
  |---|---|---|
  | Muse Glimmer, 75 % auf der Grafikkarte | 71–80 s | 3,4 |
  | Muse Glimmer, 60 % auf der Grafikkarte | 37–39 s | 8,5 |
  | Gemma 4 12B, ganz auf der Grafikkarte | 13–14 s | 77 |

  Mit 75 % passte Muse Glimmer neben den anderen Programmen nicht mehr in den Grafikspeicher
  und wich in langsamen Speicher aus; mit 60 % war es doppelt so schnell. Die Antworten
  entsprachen dem Probelauf (z. B. `irlz44 mosfet to220` → IRLZ44N, Händlerteil, TO-220;
  `HW-130 Motor Shield aliexpress` → Modul, ohne Chip). Die Denkstufe „low“ kommt an: 276 statt
  971 Tokens für dieselbe Frage.

**Stand: KI füllt vor (0.9.2, D34, Wunsch von Lukas vom 2026-11-29)**

- Letzte Stufe `assist.fill_stage` (nach der Recherche): eine Anfrage an die KI mit Eingabe,
  Suchbegriffen, belegten Werten, den Kategorien und Unterkategorien des Lagers und dem
  Anfang des geladenen Datenblatts (bis 5000 Zeichen). Antwort: bezeichnung, kategorie,
  unterkategorie, beschreibung, hersteller, aliase, notizen.
- Übernahme (`assist.fill`): nur in leere Felder (Ausnahme: Bezeichnung aus der Eingabe);
  Herkunft `kind: ai`. Kategorie über id oder Anzeigenamen der vorhandenen; sonst als neue
  vorgeschlagen (Feld „neue Kategorie“). Aliase ohne die Bezeichnung und ohne Doppelte, dazu
  die ursprüngliche Eingabe. Notizen mit Vermerk (Grundsatz 4b).
- Die Seite zeigt unter jedem vorausgefüllten Feld „Vorschlag der KI, ohne Beleg – bitte
  prüfen“ in Warnfarbe; belegte Werte grün mit Link und Textstelle.
- **Erster echter Lauf am 2026-11-29** (SearXNG, Muse Glimmer mit 60 %, Wegwerf-Lager), rund
  5 Minuten je Bauteil:
  - `irlz44 mosfet to220`: Datenblatt IRLZ44 von Vishay geladen und gelesen; Hersteller
    „Vishay Siliconix“ und Beschreibung „Power MOSFET“ belegt; Bezeichnung IRLZ44, Kategorie
    mosfets und Kennwerte in den Notizen von der KI. Die Seite von Infineon lieferte keinen
    Text (JavaScript), ihre Werte wurden abgelehnt.
  - `TP4056 Lademodul USB-C`: Datenblatt des TP4056 geladen; Hersteller „NanJing Top Power
    ASIC Corp.“ und Beschreibung belegt aus dem PDF; Notizen mit Ladespannung und -strom;
    Kategorie als neue „module“ vorgeschlagen.
  - `HW-130 Motor Shield aliexpress`: kein Datenblatt (No-Name); Beschreibung belegt von einer
    Webseite; vorhandene Kategorie und Unterkategorie (Microcontroller / Shields) gewählt.
    **Fehler der KI:** In Notizen und einem Alias steht L298N statt L293D. Genau dafür ist
    die Kennzeichnung da.

**Stand: Modellauswahl und Grafikspeicher (0.9.0, D31, Wunsch von Lukas vom 2026-11-27)**

- **Ein Modell für alle:** Seite „KI und Websuche“ (`/einstellungen/ki`, Link im Fußbereich)
  bzw. `lager ai use <Modell>`. Die Wahl steht in `config.yaml` (`llm.model`, nur diese Zeile
  wird ersetzt) und gilt im laufenden Server sofort, auch vom Handy aus (mit Schreibrecht).
  Standard ist Muse Glimmer. Die Seite listet die Modelle aus LM Studio (`lms ls`) mit Größe,
  ob geladen, und mit welchem Anteil sie jetzt auf die Grafikkarte kämen. Denkstufe ebenfalls
  dort (niedrig empfohlen).
- **Der Server lädt selbst** (`lmstudio.py`, nur bei LM Studio auf diesem Rechner und mit
  `lms`): Vor dem ersten KI-Schritt eines Vorschlags prüft er, ob das Modell geladen ist; sonst
  startet er den Server von LM Studio und lädt es mit `--gpu <Anteil>` und 30 Minuten TTL. Der
  Anteil folgt aus dem freien Grafikspeicher (nvidia-smi) minus 2,5 GB Reserve; passt das
  Modell ganz, „max“; in 5-%-Schritten abgerundet; unter 10 % nur Arbeitsspeicher. Beim
  Wechsel entlädt er das bisherige Modell. Der Schritt steht im Fortschritt („Lade Muse Glimmer
  (65 % auf der Grafikkarte) …“). `llm.manage: false` schaltet das ab.
- **Echter Lauf am 2026-11-27:** Muse Glimmer selbst geladen mit 65 % (2,1 GB schon von
  anderen belegt), Vorschlag samt Laden nach 40 s fertig, KI-Schritt 26 s. Nach dem Wechsel
  auf Gemma auf der Seite: Muse entladen, Gemma „ganz auf der Grafikkarte“ geladen, Vorschlag
  samt Laden nach 20 s, KI-Schritt 12 s.

**Stand: Recherche im Netz (Schritt 5, erste Fassung, 0.9.0, D32)**

- **Websuche:** eigene SearXNG (Wunsch von Lukas), Adresse auf der Seite „KI und Websuche“
  bzw. `lager ai searxng <Adresse>` (`websearch.searxng_url`). Die Seite prüft, ob sie sucht.
  **Betrieb mit Docker** (Entscheidung von Lukas, 2026-11-29): `tools/searxng/` enthält
  `docker-compose.yml` (nur 127.0.0.1:8888) und `config/settings.yml` (json freigeschaltet,
  keine Bremse); `tools/searxng.py start` legt einen geheimen Schlüssel in `.env` an (nicht in
  Git), startet den Container, prüft die Suche und trägt die Adresse in `config.yaml` ein.
  **In Betrieb seit 2026-11-29:** Lukas hat WSL und Docker Desktop installiert (Anleitung in
  HANDOVER.md §4a); `tools/searxng.py start` lief durch, die Suche nach „IRLZ44N datasheet“
  lieferte das Datenblatt von Infineon als ersten Treffer.
- **Ablauf je Vorschlag** (`research.py`, nach den Hinweisen der KI): bis zu drei Suchanfragen
  („<Suchbegriff> datasheet“, die Eingabe, bei Modulen der Hauptchip); die KI wählt aus der
  nummerierten Trefferliste das Datenblatt und bis zu drei Seiten (nur Nummern, keine
  Adressen); das PDF kommt in den Ordner des Vorschlags (Herkunft: Link) und beim Speichern
  ins Bauteil; die KI liest die Seiten und nennt je Feld Wert und wörtliche Textstelle.
- **Belegprüfung ohne KI:** übernommen nur, wenn die Textstelle auf der geladenen Seite steht
  und der Wert in der Textstelle (Groß/Klein, Leerzeichen, Striche und Anführungszeichen
  angeglichen) und die KI die Seite dem Bauteil zuordnet. Sonst „nicht übernommen“ mit Grund.
  Felder mit Wert bleiben unangetastet. Gefüllt werden bisher Hersteller und Beschreibung.
- **Sicherheit:** Seiten nur über http(s) und nie von Adressen im eigenen Netz, auch nicht nach
  Weiterleitung (ein Suchtreffer soll den Server nicht ins Heimnetz schicken); Größengrenzen
  3 MB (Seite) und 30 MB (PDF); Links auf der Seite nur http(s).
- **Fortschritt und Abbrechen:** Jede Stufe meldet ihre Schritte; die wartende Seite zeigt die
  letzten acht. „Vorbereiten abbrechen“ (Seite) bzw. `lager draft cancel` hört nach dem
  laufenden Schritt auf; danach lässt sich der Vorschlag von Hand ergänzen.
- **Datenblätter lesen (0.9.1, Freigabe von Lukas für `pypdf`, 2026-11-29):** Der Text der
  ersten sechs Seiten eines PDF wird gelesen; das geladene Datenblatt wird als erste Quelle
  gelesen, mit derselben Belegprüfung. Eingescannte PDFs ohne Text bringen keine Belege
  (Hinweis im Fortschritt).
- **Grenzen** (ausführlich für Lukas am 2026-11-29 erklärt): siehe „Grenzen der Recherche“.

**Grenzen der Recherche**

1. Mit Beleg gefüllt werden nur Hersteller und Beschreibung, dazu das Datenblatt als Datei.
   Alles andere füllt die KI ohne Beleg vor (D34, in Warnfarbe), Kennwerte stehen nur in den
   Notizen (frei formuliert, ohne Gewähr); eigene Felder dafür hat die `part.yaml` nicht.
2. Nur was wörtlich in einer geladenen Quelle steht, wird übernommen. Steht ein Wert nur
   sinngemäß da oder verteilt auf mehrere Stellen, fällt er durch („nicht übernommen“).
3. Gelesen werden die ersten 6 Seiten eines PDF und die ersten 6000 Zeichen je Quelle, höchstens
   vier Quellen je Bauteil. Was weiter hinten steht, sieht die KI nicht.
4. Eingescannte PDFs und Bilder in Webseiten liefern keinen Text (keine Texterkennung). Nur
   die Fotos, die Lukas selbst aufnimmt, liest das Modell (Stufe 0).
5. Viele Händler- und Herstellerseiten sperren automatische Abrufe oder laden ihre Inhalte erst
   per JavaScript; dann ist die Seite leer oder nicht ladbar.
6. Die KI wählt die Quellen. Sie kann ein falsches Datenblatt wählen (ähnliche Teilenummer);
   die Belegprüfung schützt die Werte, nicht die Wahl des PDFs. Darum prüft Lukas das
   Datenblatt vor dem Speichern (Link auf der Prüfseite).
7. No-Name-Module (AliExpress, Amazon) haben oft kein Datenblatt; dann findet die Suche
   höchstens Shop- oder Forenseiten, und die Werte bleiben leer.
8. Tempo: mit Muse Glimmer etwa 2–4 Minuten je Bauteil (vier bis sechs KI-Anfragen), mit
   Gemma etwa eine Minute; nacheinander, nicht gleichzeitig.
9. Die Ergebnisse hängen von SearXNG ab: Sie fragt öffentliche Suchmaschinen, die automatische
   Anfragen zeitweise drosseln oder sperren können.

**Datenquellen (Recherche vom 2026-11-27, Wunsch von Lukas: nicht nur ein Händler)**

| Quelle | Zugang | Eignung |
|---|---|---|
| Mouser Search API | kostenloser Schlüssel, 30 Aufrufe/min | **angebunden seit 0.10.0** (D35); Stichwortsuche unscharf, genaue Suche nur mit voller Bestellnummer; Beschreibungen und Kategorien kommen auf Deutsch |
| DigiKey Product Information API v4 | kostenlos auf developer.digikey.com, OAuth2 (Client-ID und -Secret), Grenzen je Minute und Tag | sehr gute Kennwerte und Datenblatt-Links; erste Wahl neben Mouser |
| TME API (Polen, EU) | kostenlose Anmeldung auf developers.tme.eu, Token, Testumgebung | Suche, technische Parameter, Datenblätter; Händler in der EU |
| Farnell/element14 Product Search API | kostenloser Schlüssel über partner.element14.com | Suche und Datenblatt-Links; Grenzen erst nach Anmeldung sichtbar |
| Nexar/Octopart | kostenlose Stufe nur einmalig ca. 100–1000 Teile | für ein Lager auf Dauer zu knapp |
| LCSC/JLCPCB | keine offizielle Such-Schnittstelle | später für KiCad-Dateien (`easyeda2kicad`, nur privat) |
| Websuche für Stufe 5 | SearXNG auf eigenem Rechner (ohne Schlüssel) oder Brave Search API (5 $ Guthaben im Monat, Kreditkarte nötig) | **SearXNG gewählt** (Lukas, 2026-11-27); nötig für No-Name-Teile |

Vorschlag: Schlüssel bei DigiKey und TME beantragen (beide kostenlos), Mouser bleibt dabei.
Jede Quelle wird eine eigene Stufe mit eigener Herkunft („von
DigiKey“); was keine Quelle kennt, recherchiert Stufe 5. Grenzen und Bedingungen stehen erst
nach der Anmeldung verbindlich fest und sind vor dem Anbinden zu prüfen. DigiKey: später,
Lukas bekommt gerade keinen Schlüssel (2026-11-27).

**Einstellungen** in der lokalen `config.yaml` (Vorlage: `config.example.yaml`):
`mouser.api_key` (nie in Git), `llm.base_url` (LM Studio, bei Lukas Port 1235), `llm.model`
(Standard Muse Glimmer), `llm.reasoning_effort` (Standard `low`), `llm.timeout` (600 s),
`llm.manage` (Server lädt Modelle selbst, Standard ja), `llm.gpu_reserve_gb` (2,5),
`llm.lms_path` (falls `lms` woanders liegt), `websearch.searxng_url`.

**Später zu entscheiden:** welche Händler-Schlüssel Lukas beantragt (DigiKey später); ob
KiCad-Dateien von LCSC (`easyeda2kicad`) genutzt werden (nur privat); ob Kennwerte eigene
Felder bekommen. Entschieden am 2026-11-29: SearXNG mit Docker auf diesem PC, PDF-Leser `pypdf`.

**Bewusst nicht:** Meta Muse (Cloud-Agent): in der EU nicht verfügbar, läuft in Metas
Rechenzentrum und erreicht das Heimnetz nicht. LM Studio Bionic ist als Steuerpult am PC
möglich, über den MCP-Server (Schritt 7).

**Probelauf (Schritt 0)**

Gelaufen in der Nacht vom 26. auf den 27.11.2026 auf Lukas' PC (RTX 5070 Ti mit 16 GB, Ryzen 9
9900X3D, 31 GB RAM) mit `tools/probelauf.py reihe`: alle drei Modelle, die in LM Studio liegen,
jedes in zwei Denkstufen („standard“ und „niedrig“ = `reasoning_effort: low`, das Modell denkt
kürzer nach). Aufgaben:

- **A** Suchbegriffe bilden und einordnen, 12 Eingaben von genau (`ne555`) bis vage
  (`HW-130 Motor Shield aliexpress`); dazu `bc525`, das nicht zu einem bekannten Typ
  „verbessert“ werden darf.
- **B** acht Werte mit wörtlichem Beleg aus einem Shop-Text lesen; drei davon stehen nicht im
  Text und müssen leer bleiben (Abmessungen, Gewicht, Hersteller).
- **C** mit einem Such-Werkzeug (feste Trefferliste) das Datenblatt zum HW-130 finden; richtig
  ist das des Herstellers (TI), nicht eine Kopie.
- **D** ein Bauteil auf einem Foto erkennen (Raspberry Pi Pico).

| Modell (alle 4 Bit, Q4_K_M) | Denken | A Suchbegriffe | B Belege | C Hersteller-Datenblatt | D Bild | Tokens/s | s je Suchbegriff | Dauer gesamt |
|---|---|---|---|---|---|---|---|---|
| Gemma 4 12B (7,6 GB, ganz auf der Grafikkarte) | niedrig | 11 von 12 | 8 von 8, nichts erfunden | ja | richtig | 78 | 11 | 3 min |
| | standard | 11 von 12 | 8 von 8, nichts erfunden | ja | falsch („Raspberry Pi Model B+“) | 78 | 11 | 3 min |
| Muse Glimmer 28B (18 GB, 82 % auf der Grafikkarte) | niedrig | 11 von 12 | 8 von 8, nichts erfunden | ja | richtig | 16 | 19 | 5 min |
| | standard | 11 von 12 | 8 von 8, nichts erfunden | ja (nach 13 Suchen) | richtig | 16 | 74 | 18 min |
| Qwen 3.8 27B (18 GB, 80 % auf der Grafikkarte) | niedrig | 10 von 12 | 8 von 8, nichts erfunden | ja | richtig | 26 | 17 | 4 min |
| | standard | 11 von 12 | 8 von 8, nichts erfunden | ja | richtig | 26 | 74 | 17 min |

Was dabei auffiel:

- **HW-130:** Kein Modell weiß aus dem Namen allein, dass ein L293D darauf sitzt (der eine
  Fehler in A bei allen). Mit dem Such-Werkzeug (C) fanden es alle und wählten das Datenblatt
  von TI. Die Recherche-Stufe 5 ist also nötig und klappt.
- **Belege:** Alle Modelle haben jeden Wert wörtlich belegt und die drei Fallen leer gelassen.
- **Denkstufe:** „niedrig“ ist bei Muse Glimmer und Qwen etwa viermal so schnell, ohne
  schlechtere Ergebnisse (Qwen ordnete in „niedrig“ zusätzlich den LM317 als „generisch“ ein).
  Bei Gemma ändert die Stufe nichts am Tempo.
- **Selbsteinschätzung** (Feld „sicherheit“): Gemma meldet immer „hoch“, auch beim falschen
  Bild und bei `bc525`. Muse Glimmer meldet bei `bc525`, beim HW-130 und beim Joy-It-Shield
  „mittel“ oder „gering“. Das Programm prüft Belege ohnehin selbst; als Warnung taugt aber nur
  die Angabe von Muse Glimmer.
- **Ohne Beleg ergänzt:** Für `bc525` schreiben Gemma und Qwen (niedrig) ohne Beleg
  „NPN-Transistor“, Qwen (niedrig) dazu Hersteller, jeweils mit „hoch“. Muse Glimmer lässt beides
  leer. Gemma schreibt „unbekannt“ oder „N/A“, wo das Feld leer bleiben soll; das Programm muss
  solche Platzhalter leeren.
- **Tempo:** Gemma passt ganz auf die Grafikkarte und ist etwa fünfmal so schnell wie Muse
  Glimmer. Muse Glimmer lief mit 16 statt 9,5 Tokens/s am Vortag, weil mehr Grafikspeicher frei
  war (82 % statt 65 % des Modells auf der Karte).

**Empfehlung (entscheidet Lukas):** Muse Glimmer mit Denkstufe „niedrig“ als Standard: so
viele Treffer wie Gemma, das Bild in beiden Stufen richtig, ehrliche Selbsteinschätzung, nichts
ohne Beleg ergänzt. Rund 20 s je KI-Schritt; ein Vorschlag mit geschätzt drei bis sechs
KI-Schritten dauert damit ein bis zwei Minuten. Gemma 4 12B als schnelle Wahl (rund 10 s je
Schritt), wenn die Grafikkarte belegt ist; Bilder und Selbsteinschätzung dann mit Vorsicht.
Qwen bringt gegenüber Muse Glimmer keinen Vorteil. Zwei Modelle zugleich passen nicht in die
16 GB; eingestellt wird eines (`llm.model`). Die Denkstufe kommt in Schritt 3 als Einstellung
dazu.

**Mouser:** Am 26. und 27.11. kam „Invalid unique identifier“: Der damals eingetragene
Schlüssel gehörte zu einer anderen Mouser-Schnittstelle, nicht zur Search API (Lukas hat das
am 2026-12-04 herausgefunden und den richtigen eingetragen, nur in der lokalen `config.yaml`).
**Test am 2026-12-04 mit `probelauf.py mouser`:**

| Eingabe | Stichwortsuche | Genaue Suche (Bestellnummer) |
|---|---|---|
| `irlz44` | 8 Treffer, zuerst IRLZ44NPBF (Infineon), dann IRLZ44-Varianten von Vishay | – |
| `IRLZ44N` | 83 Treffer, das richtige zuerst, dahinter fremde Teile | 0 (nur die volle Bestellnummer passt) |
| `IRLZ44NPBF` | – | genau 1: Infineon, mit Datenblatt |
| `pico h` | 547 Treffer; SC0917 (Raspberry Pi Pico H) an zweiter Stelle | `SC0917`: genau 1 |
| `bc525` | 2 Treffer, beide fremd (Relais, Kabel) | – |
| `lm317` | 133 Treffer, Varianten von TI, oft ohne Datenblatt | – |
| `HW-130` | 130 Treffer, alle fremd (Steckverbinder von Samtec) | 0 |
| `TP4056` | 6 Treffer, nur Entwicklungsplatinen anderer Firmen, nicht der Chip | – |

Folgerungen für Schritt 2: Die Stichwortsuche ist unscharf und darf nie ungeprüft ein Teil
wählen; vorausgewählt wird nur ein Treffer, dessen Bestellnummer genau passt (genaue Suche mit
den Suchbegriffen der KI). Sonst eine Auswahlliste zum Antippen, und No-Name-Teile wie HW-130
gehen an die Recherche. Viele Treffer haben keinen Datenblatt-Link; dann bleibt das Datenblatt
Aufgabe der Recherche.

**Echter Lauf der Mouser-Stufe am 2026-12-23** (0.10.0, Schlüssel aus der lokalen
`config.yaml`). Nur die Suche, mit angenommenen Suchbegriffen der KI:

| Eingabe | Ergebnis | Liste |
|---|---|---|
| `irlz44` | übernommen: IRLZ44 (Vishay / Siliconix, ein altes Teil mit genau dieser Nummer) | darunter sechs ähnliche, auch IRLZ44NPBF |
| `IRLZ44N` | Auswahlliste | IRLZ44NPBF (genau, über den Suchbegriff der KI) |
| `IRLZ44NPBF` | übernommen: Infineon, mit Datenblatt | – |
| `pico h` | Auswahlliste | SC0917 (genau, über den Suchbegriff der KI) |
| `bc525` | kein passendes Teil (die zwei fremden Treffer fallen durch den Filter) | – |
| `lm317` | Auswahlliste | LM317T von ST, onsemi und TI, dahinter fünf Varianten |
| `HW-130` (Modul) | kein Teil, eine Anfrage | – |
| `TP4056` | Auswahlliste | nur ein Entwicklungsmodul von DFRobot (der Chip selbst ist nicht im Sortiment) |
| `NE555P dip8` | übernommen: NE555P (Texas Instruments), ohne Datenblatt bei Mouser | zwei Varianten |

Ganzer Durchlauf mit Muse Glimmer (geladen), Mouser und SearXNG im Wegwerf-Lager
(`tools/demo_server.py --ki`):

| Eingabe | Dauer | Was herauskam |
|---|---|---|
| `IRLZ44NPBF` | 1 min 28 s | Bezeichnung, Hersteller, Beschreibung und Datenblatt von Mouser; Recherche entfällt; die KI ergänzt Kategorie `mosfets`, einen Alias und Notizen |
| `irlz44n mosfet` | 5 min | Auswahlliste mit IRLZ44NPBF; Recherche lädt das Datenblatt von Infineon und belegt Hersteller und Beschreibung daraus; die KI schlägt die Bezeichnung IRLZ44N vor |
| `HW-130 Motor Shield` | 3 min 13 s | Mouser nur genau gesucht, nichts gefunden; Beschreibung aus dem Netz belegt; Kategorie `microcontroller` / `Shields` von der KI |

Ein genauer Treffer bei Mouser spart also die Recherche und damit rund drei Minuten. Das
Datenblatt des IRLZ44N von Mouser ist ein PDF, dessen Text sich nicht lesen lässt (nur
Zeichennamen); die Notizen der KI stammen in diesem Fall aus ihrem Wissen, nicht aus dem
Datenblatt.

**Stand: Foto als Eingabe (Schritt 6, 0.11.0, D36, Auftrag von Lukas vom 2026-12-23)**

Lukas' Wunsch: ein Knopf, der die Kamera öffnet; auslösen, bestätigen, und der Vorschlag
entsteht von selbst. Der Knopf soll auf „Neues Bauteil“ neben „Vorschlag erstellen“ sitzen,
und mehr als ein Foto soll möglich sein.

- **Knopf „Foto“** im Kasten „Automatisch ergänzen“ auf `/neu`, neben „Vorschlag erstellen“.
  Dahinter steht ein Dateifeld mit `accept="image/*" capture="environment"`: Am Handy öffnet
  es die Kamera-App (Rückkamera); Auslösen und „OK“ gehören zur Kamera-App. Das geht ohne
  HTTPS. Am PC öffnet derselbe Knopf die Dateiauswahl; so gehen auch Screenshots einer
  Shop-Seite (Grundsatz 6).
- **Ablage statt Wartezeit (seit 0.12.0, Wunsch von Lukas vom 2026-12-23):** Nach dem Foto
  zeigt die Seite die Vorschaubilder und drei Knöpfe in einer Zeile: „Vorschlag erstellen“
  schickt die Fotos ab, „+ Foto“ nimmt noch eines dazu (bis zu vier, etwa Bauteil und Etikett
  der Tüte), „✕“ verwirft sie. Solange Fotos in der Ablage liegen, ist das Textformular
  ausgeblendet; am Handy passt so alles auf einen Blick. In 0.11.0 entstand der Vorschlag
  fünf Sekunden nach dem Foto von selbst; das wollte Lukas nicht. Ohne JavaScript ist es ein
  normales Formular mit eigenem Knopf.
- **Verkleinern im Browser:** Vor dem Senden rechnet die Seite jedes Foto auf höchstens
  1600 Pixel Kantenlänge herunter und speichert es als JPEG neu. Das spart Zeit im WLAN und
  beim Modell, entfernt die Angaben in der Bilddatei (Ort, Gerät) und braucht kein neues
  Paket. Gelingt es nicht, geht das Original hinaus (Grenze 15 MB je Foto).
- **Vorschlag:** `POST /neu/foto` legt einen Vorschlag ohne Eingabe an; die Fotos liegen in
  seinem Ordner unter `images/foto-1.jpg` … (Format am Inhalt erkannt: JPEG, PNG, WebP; der
  Name vom Handy zählt nicht). Die Seite kommt sofort zurück; alles Weitere macht der
  Arbeiter. In Listen heißt der Vorschlag „Foto“, bis der Suchbegriff gelesen ist.
- **Neue Stufe ganz vorn** (`photo.py`): Die KI bekommt alle Fotos in einer Anfrage und
  antwortet nach Schema: `gelesen` (jede Beschriftung, wörtlich), `suchbegriff`, `gesehen`,
  `sicherheit`. Der Suchbegriff wird zur Eingabe; ab da laufen die Stufen wie bisher
  (Suchbegriffe, Mouser, Recherche, Vorausfüllen). Die Bezeichnung trägt die neue Herkunft
  `photo`: „von der KI aus dem Foto gelesen – bitte prüfen“ (Warnfarbe). Die KI darf sie beim
  Vorausfüllen durch die übliche Bezeichnung ersetzen, wie eine getippte Eingabe.
- **Nichts zu erkennen, keine KI:** Dann bleibt die Eingabe leer, die übrigen Stufen laufen
  nicht (es gibt nichts zu suchen), und der Vorschlag ist trotzdem fertig, mit den Fotos und
  einem Hinweis. Ist die KI nicht erreichbar, steht der Vorschlag auf „Fehler“; „Erneut
  vorbereiten“ liest die Fotos noch einmal.
- **Prüfseite:** Kasten „Foto“ mit Vorschaubildern (Antippen öffnet das Foto groß), dem
  gelesenen Text, dem Suchbegriff und der Selbsteinschätzung der KI. Ein falscher oder
  fehlender Suchbegriff lässt sich berichtigen: Es entsteht ein neuer Vorschlag mit der
  berichtigten Eingabe, die Fotos kommen als Kopie mit, der alte wandert samt allem Geladenen
  in den Papierkorb (`drafts.retry_with`). Das gibt es bei jedem Vorschlag, auch bei
  getippten. (Bis 0.16.0 als aufklappbares Formular „Falscher Suchbegriff?“, seit 0.17.0
  über „Erneut vorbereiten“, siehe „Stand: Prüfseite entschlackt“.)
- **Beim Speichern** kommen die Fotos wie jede Datei des Vorschlags in den Ordner des
  Bauteils (`images/`). Das passt zu Lukas' Wunsch für später, ein Bild je Bauteil zu haben
  (§10 „Ideen für später“, C).
- **Zugänge:** Seite; CLI `lager draft new --foto <Datei> [--foto …]` und
  `lager draft retry <ID> "<Suchbegriff>"`; API `POST /api/v1/drafts/photo` (Formularfeld
  `photos`) und `POST /api/v1/drafts/{id}/retry`.
- **Grenzen:** Lasergravur auf kleinen Gehäusen ist auf einem Handyfoto oft nicht lesbar, und
  ein SMD-Code ist keine Bestellnummer. Am verlässlichsten ist das Etikett der Händlertüte.
  Den Strichcode liest das Modell nicht (eigener Schritt mit einem zusätzlichen Paket). Das
  gewählte Modell muss Bilder lesen können (die Seite „KI und Websuche“ zeigt es an). Mit
  `capture` öffnet das Handy die Kamera, nicht die Galerie. Bisher nur mit einem
  nachgebauten Etikett geprüft, noch nicht mit Fotos echter Bauteile.
- **Echter Lauf am 2026-12-23** (Muse Glimmer, Wegwerf-Lager, nachgebautes Tütenetikett als
  Bild): Die KI las alle sechs Zeilen richtig und bildete den Suchbegriff `NE555P`
  (33 Sekunden, Sicherheit „hoch“). Danach übernahm Mouser den NE555P (Texas Instruments),
  die Recherche lud das Datenblatt von ti.com, die KI ergänzte Kategorie, Aliase und
  Notizen: fertig nach 2 Minuten 30 Sekunden. Ein zweiter Vorschlag mit zwei Fotos wurde
  ebenso gelesen (35 Sekunden). Im Browser bei 375 px geprüft: Knopf, Vorschaubilder,
  Herunterzählen, zweites Foto, Weiterleitung, Prüfseite mit Foto und gelesenem Text.

**Stand: Symbol-Knöpfe und Desktop-Layout (0.18.0, D44 und D45, Wünsche von Lukas vom 2026-12-25)**

*Knopfzeile der Prüfseite (D44).* Die vier Knöpfe am Ende von „Vorschlag prüfen“ sind
Symbole auf deckender Farbe, ohne Beschriftung, in einer Zeile auch am Handy:

- ganz links **rot die Mülltonne**: Vorschlag verwerfen;
- **gelb der links drehende Pfeil**: erneut vorbereiten (führt zur Seite mit dem Suchbegriff);
- **gelb der durchgestrichene Einkaufswagen**: erneut vorbereiten ohne Mouser. Das Symbol ist
  ein Versuch, Lukas wusste noch keines. Nach einem Versuch ohne Mouser zeigt der erste gelbe
  Knopf statt des Pfeils den Einkaufswagen („mit Mouser“);
- ganz rechts **grün der Haken**, breiter als die anderen: Bauteil anlegen bzw. aktualisieren.

Der Name jedes Knopfs steht in `aria-label` und `title` (am PC als Tooltip beim Zeigen).
Die Farben sind in hellem und dunklem Design dieselben.

*Desktop-Layout (D45).* Ab 960 px Breite steht links ein Menü mit drei Einträgen:
**Startseite**, darunter abgesetzt **Lager** und **Einstellungen**. Darunter (Handy, schmale
Fenster) ist es unsichtbar; die mobile Seite bleibt, wie sie war.

- **Startseite** (`/start`, neu): Kacheln mit Zahlen aus dem Index (Bauteile, Lagerfächer,
  Vorschläge zum Prüfen, Papierkorb), die Kategorien mit Zahl, „Neues Bauteil anlegen“. Der
  Inhalt ist ein erster Vorschlag; Lukas hat nur gesagt, dass es sie geben soll.
- **Lager** (`/`): die Trefferliste wie bisher. Dazu zählen alle Seiten des Lagers
  (Bauteil, Neues Bauteil, Fächer, Papierkorb, Vorschlag).
- **Einstellungen** (`/einstellungen`, neu): Lager-Ordner mit „Ordner neu einlesen“ und
  „Lager-Ordner ändern“, Links zu „KI und Websuche“, Papierkorb und Etiketten, An-/Abmelden,
  Version. Das ist, was am Handy im Fußteil der Lager-Seite steht.
- Am PC entfällt deshalb der Fußteil unter der Lager-Seite, und „Lager“ steht nicht mehr
  in der Kopfzeile, sondern im Menü. Beim Drucken (Etiketten) gibt es kein Menü.
- **Offen:** Die Adresse `/` zeigt weiter das Lager, damit sich am Handy nichts ändert. Wer
  am PC die Adresse des Servers öffnet, landet also im Lager, nicht auf der Startseite.
- **Geprüft:** Tests; im Wegwerf-Lager bei 1280 px (Menü, alle drei Seiten, Knopfzeile) und
  bei 375 px (kein Menü, Knopfzeile in einer Zeile, Speichern über den grünen Knopf).

**Stand: Prüfseite entschlackt (0.17.0, D43, Wunsch von Lukas vom 2026-12-25)**

Lukas: Auf „Vorschlag prüfen“ steht zu viel, das Prüfen fällt schwer.

- **Der Erklärkasten ist weg** („Noch ist nichts gespeichert …“, „Gelb markierte Werte …“).
  Woher ein Wert kommt, steht weiter unter jedem Feld.
- **„Falscher Suchbegriff? Mit einem anderen neu suchen“ ist weg.** Der Suchbegriff lässt
  sich jetzt über die Knöpfe „Erneut vorbereiten“ und „ohne Mouser“ ändern: Beide führen
  auf eine kleine Seite (`GET /vorschlag/<ID>/erneut`, Vorlage `retry.html`) mit dem
  Suchbegriff als Vorgabe; erst dort startet die Vorbereitung.
- **Was der Start tut** (`POST /vorschlag/<ID>/erneut`, Felder `eingabe` und `mouser`):
  anderer Suchbegriff → neuer Vorschlag mit dieser Eingabe (`drafts.retry_with`, Fotos und
  Lagerfach kommen mit, mit oder ohne Mouser je nach Knopf); derselbe Suchbegriff → wie
  bisher: der einfache Knopf lässt die Stufen am selben Vorschlag noch einmal laufen
  (`requeue`), „ohne Mouser“ und „Erneut mit Mouser“ fangen von vorn an (`restart`, bei Fotos
  ab dem Lesen der Fotos). Groß- und Kleinschreibung zählt als anderer Suchbegriff.
- **Alle Knöpfe des Vorschlags stehen in einer Zeile am Ende der Seite** (zweiter Wunsch am
  selben Tag): „Bauteil anlegen“ (bzw. „Bauteil aktualisieren“), „Verwerfen“, „Erneut
  vorbereiten“, „ohne Mouser“. Am PC ist das eine Zeile, am Handy (375 px) bricht sie in
  zwei Reihen um. Vorher standen die Knöpfe zum Vorbereiten im KI-Kasten, in der
  Fehlermeldung oder gar nicht; den einfachen Knopf gibt es jetzt immer, auch ohne KI und
  ohne Mouser, weil der Suchbegriff über ihn geändert wird. Der erklärende Absatz zu „ohne
  Mouser“ steht auf der kleinen Seite.
- **Der Fußteil steht nur noch unter der Startseite** (Trefferliste, auch mit Suche oder
  Kategorie): Zahl der Bauteile, Lager-Ordner, Papierkorb, Vorschläge, „KI und Websuche“,
  „Ordner neu einlesen“, „Lager-Ordner ändern“, An-/Abmelden, Version. Alle anderen Seiten
  enden ohne ihn; zurück führt „Lager“ oben links.
- **Geprüft:** Tests; mit echtem Mouser im Wegwerf-Lager bei 375 px und am PC (Prüfseite,
  Knopfzeile, Speichern über den Knopf in der Zeile, Seite „Erneut vorbereiten ohne Mouser“,
  Start mit anderem Suchbegriff, Fußteil nur auf der Startseite).

**Stand: vorhandenes Bauteil neu ergänzen (0.16.0, D42, Wunsch von Lukas vom 2026-12-25)**

Lukas möchte ein vorhandenes Bauteil neu verarbeiten lassen können, wenn das herausgesuchte
Bild, der Titel oder die Beschreibung nicht passen.

- **Knopf „Neu ergänzen“** auf der Bauteilseite, neben Bearbeiten, Umbenennen und Löschen (am
  Handy zwei Reihen mit je zwei Knöpfen). Er führt auf eine eigene Seite: Suchbegriff
  (Vorgabe ist die Bezeichnung; mit der vollen Bestellnummer findet Mouser ein anderes Teil
  und damit ein anderes Bild) und, wenn Mouser eingerichtet ist, das Häkchen „Ohne Mouser“.
- **Es entsteht ein Vorschlag für dieses Bauteil** (`target` in `draft.yaml`). Er wird wie
  jeder andere im Hintergrund vorbereitet und geprüft; alle Werkzeuge der Prüfseite gelten
  auch hier (anderen Treffer von Mouser übernehmen, erneut vorbereiten, ohne Mouser, anderer
  Suchbegriff). **Am Bauteil ändert sich erst etwas beim Speichern** (Grundsatz 1).
- **Prüfseite:** Ein Kasten nennt das Bauteil und zeigt, was sich ändern würde („Bezeichnung
  bisher“, „Beschreibung bisher“, „Hersteller bisher“). Im Formular stehen die neuen Werte;
  was der Vorschlag nicht liefert, bleibt vom Bauteil. Immer vom Bauteil kommen Lagerfach,
  Menge, Kategorie und Unterkategorie. Aliase und Tags werden zusammengeführt, damit alte
  Bezeichnungen (QR-Etiketten) nicht verloren gehen. Eigene Notizen bleiben; nur eine frühere
  KI-Zusammenfassung wird durch die neue ersetzt. Der Knopf heißt „Bauteil aktualisieren“.
- **Speichern** (`drafts.revise`) aktualisiert das Bauteil statt eines neuen: Angaben
  ersetzen, bei geänderter Bezeichnung umbenennen (die alte bleibt als Alias), bei geänderter
  Kategorie verschieben. Dateien des Vorschlags kommen dazu, außer es gibt sie im Bauteil
  schon mit demselben Inhalt. Ein neues Bild wird das Bauteilbild, das bisherige bleibt als
  `foto-<n>` im Ordner; das Häkchen „Das neue Bild als Bauteilbild übernehmen“ lässt sich
  abwählen (der Vorschlag wandert dann mit dem Bild in den Papierkorb). Im Bauteil wird
  nichts überschrieben oder gelöscht. Danach zeigt die Bauteilseite das Ergebnis.
- **Kein Doppel:** Das Bauteil selbst gilt bei seinem Vorschlag nicht als „gibt es schon“.
  Gehören die neue Bezeichnung oder ein Alias zu einem anderen Bauteil, wird nichts geändert.
- **Zugänge:** Seite; CLI `lager draft new --teil <Bezeichnung> [Suchbegriff]`, danach
  `lager draft save <ID>` (aktualisiert; was weder angegeben noch vorgeschlagen ist, bleibt);
  API `POST /api/v1/drafts` mit `part`.
- **Grenzen:** Ein anderes Bild kommt nur über einen anderen Treffer bei Mouser oder ein
  eigenes Foto („Foto aufnehmen“ auf der Bauteilseite); die Recherche im Netz sucht keine
  Bilder. Mit demselben Suchbegriff und denselben Quellen kommt meist dasselbe Ergebnis.
- **Geprüft:** mit Attrappen in den Tests; mit echtem Mouser im Wegwerf-Lager bei 375 px:
  IRLZ44N mit dem Suchbegriff `IRLZ44NPBF` neu ergänzt. Der Vorschlag zeigte „bisher“ und
  die neuen Werte; nach „Bauteil aktualisieren“ hieß das Bauteil IRLZ44NPBF (Alias IRLZ44N),
  hatte das Produktbild und das Datenblatt von Mouser dazu, Lagerfach und Menge unverändert.

**Stand: Gemini als wählbare KI, die lokale KI springt ein (0.15.0, D41, Auftrag von Lukas vom 2026-12-25)**

Lukas möchte ein Cloud-Modell zum Vervollständigen nutzen können. Zuerst war Claude
(Anthropic) mit einem Kostenwächter gebaut; Lukas hat das am selben Tag zurückbauen lassen und
stattdessen die kostenlose Gemini API gewählt, mit der lokalen KI als Rückfall, wenn das
Tageslimit aufgebraucht ist.

- **Wählbar:** Auf der Seite „KI und Websuche“ steht oben „Welche KI“: LM Studio (lokal, wie
  bisher) oder Gemini. Die Wahl steht in `llm.provider` und gilt für alle KI-Schritte (Foto
  lesen, Suchbegriffe, Quellen wählen und lesen, Vorausfüllen). Kennzeichnung und
  Belegprüfung bleiben gleich.
- **Zugang:** ein Schlüssel aus Google AI Studio, nur in der lokalen `config.yaml`
  (`gemini.api_key`) oder in der Umgebungsvariablen `GEMINI_API_KEY`; die Seite zeigt nur, ob
  einer eingetragen ist. Angesprochen wird die Schnittstelle `generateContent` von Google
  direkt, ohne zusätzliches Paket (`gemini.py`). Die Antwort wird über ein Antwortschema
  (`responseJsonSchema`) verlangt; Fotos gehen als Daten mit.
- **Modell:** Vorgabe `gemini-3.5-flash-lite` (im echten Lauf das einzige, das zuverlässig
  und schnell antwortete); zur Auswahl stehen `gemini-3.6-flash`, `gemini-3.8-flash` und
  `gemini-helium`, jede andere Kennung von Google lässt sich eintragen.
- **Limit erreicht, lokale KI übernimmt** (`llm.chat_json`): Antwortet Google mit 429
  (Grenze erreicht) oder 503 (überlastet), macht Gemini Pause und dieselbe Anfrage geht an die
  lokale KI. Solange die Pause läuft, wird Gemini gar nicht gefragt; danach von selbst wieder.
  - Tageslimit: Pause bis zum Tageswechsel bei Google (Mitternacht Pazifikzeit, etwa 9 Uhr
    deutscher Zeit).
  - Grenze je Minute: bis zu einer Minute warten und einmal wiederholen; hilft das nicht,
    15 Minuten Pause.
  - Art der Grenze unklar: 15 Minuten Pause.
  - Überlastet (503), keine Antwort binnen 60 Sekunden oder kein Netz: 2 Minuten Pause.
  - Der Vorschlag sagt im Fortschritt „Gemini macht Pause bis … : die lokale KI übernimmt“;
    die Seite „KI und Websuche“ zeigt die Pause und hat einen Knopf „Pause aufheben“.
  - Ohne eingerichtete lokale KI scheitert der Vorschlag mit dem Grund; die Seite warnt davor.
- **Andere Fehler wechseln nicht:** Ein abgelehnter Schlüssel oder ein unbekanntes Modell
  sollen auffallen und nicht still von der lokalen KI überdeckt werden.
- **Bewusst so:** Pause und Zähler stehen nur im Arbeitsspeicher des Servers; nach einem
  Neustart wird Gemini wieder gefragt und macht bei erreichter Grenze sofort wieder Pause.
  Woran sich Tages- und Minutengrenze in der Fehlerantwort unterscheiden, beschreibt Google
  nicht; das Programm sucht nach einem Hinweis auf den Tag und rechnet sonst mit einer
  kurzen Pause. Die wirklichen Grenzen des kostenlosen Tarifs stehen nur in Googles Konsole
  (aistudio.google.com/rate-limit).
- **Kosten und Datenschutz:** Kostenlos ist es nur, solange das Google-Projekt des Schlüssels
  keine Abrechnung hat. Mit Gemini gehen Eingaben, Fotos und gelesene Seitentexte an Google.
  Laut Googles Bedingungen (Stand 2026-12-25) gelten für Nutzer im EWR auch im kostenlosen
  Tarif die Datenregeln des Bezahltarifs; eine Klausel dort erlaubt im EWR für Angebote an
  andere Nutzer nur den Bezahltarif. Ob das ein privates Werkzeug für eine Person betrifft,
  ist unklar und Lukas' Entscheidung.
- **Zugänge:** Seite; CLI `lager ai provider <lmstudio|gemini>`, `lager ai gemini [--modell]`,
  `lager ai status` zeigt beides.
- **Geprüft:** mit Attrappen in den Tests (Anfrage, Grenzen, Pause, Wechsel auf die lokale KI
  mitten im Vorschlag, Seite, CLI); die Seite bei 375 px (`tools/demo_server.py
  --gemini-ansicht`: Platzhalter statt Schlüssel). Mit dem Platzhalter ging eine echte
  Anfrage an Google hinaus und wurde wie erwartet abgelehnt.
- **Echter Lauf am 2026-12-25** (Schlüssel von Lukas, `gemini-3.5-flash-lite`, je eine
  Anfrage je Aufgabe): Google nimmt das Antwortschema aller fünf Aufgaben an. Einordnung
  0,7 s, Foto lesen 1,9 s (nachgebautes Tütenetikett: alle sechs Zeilen richtig,
  Suchbegriff `NE555P`), Quellen wählen 2,2 s, Seite lesen 0,6 s (Hersteller und
  Beschreibung mit wörtlichem Beleg), Vorausfüllen 0,9 s. Zum Vergleich: das lokale Modell
  braucht je Schritt 20 bis 40 Sekunden. Beim Vorausfüllen nannte Gemini als Aliase auch
  verwandte, aber andere Bauteile (SE555, ICM7555): Solche Vorschläge bleiben als
  „Vorschlag der KI“ gekennzeichnet und gehören geprüft.
  Am selben Tag meldeten `gemini-3.8-flash` und `gemini-helium` hohe Nachfrage (503) oder
  antworteten gar nicht (Zeitüberschreitung); `gemini-3.6-flash` brauchte 21 s für eine
  einfache Frage. Daraufhin wurde die Vorgabe auf Flash-Lite gestellt und eine ausbleibende
  Antwort wie eine Überlastung behandelt.
  **Noch nicht geprüft:** wie die Fehlerantwort bei erreichtem Tageslimit wirklich aussieht,
  wie hoch die Grenzen sind, ein ganzer Vorschlag über den Server und der Wechsel auf die
  lokale KI mit dem echten LM Studio.
- **Claude, zurückgebaut:** Die Fassung mit Claude (Paket `anthropic`, Budget,
  Verbrauchsbuch) steht nicht im Repository. Was dafür nachgeschlagen wurde: Die Claude API
  wird über ein Console-Konto mit vorab gekauftem Guthaben abgerechnet, nicht über ein
  claude.ai-Abo; das Guthaben lässt sich nicht per Schnittstelle abfragen.

**Recherche: kostenlose Cloud-Modelle (2026-12-25, Frage von Lukas)**

Gesucht war ein kostenlos nutzbares Cloud-Modell, das Fotos liest, nach Schema antwortet und
10 000 bis 30 000 Token Eingabe verträgt. Stand der Anbieterseiten vom 2026-12-25; vieles
ändert sich schnell.

| Anbieter | Kostenlos? | Eignung |
|---|---|---|
| Google Gemini API | ja, ohne Zahlungsdaten | **gewählt**: liest Bilder, verträgt lange Eingaben. Offen: die wirklichen Grenzen je Tag (nur in der Konsole zu sehen) und die Klausel für Nutzer im EWR |
| OpenRouter (kostenlose Modelle) | ja, 50 Anfragen am Tag | nur zwei kostenlose Modelle mit Bild und Schema; die Auswahl wechselt, Datenschutz unklar; reicht für etwa 8 bis 16 Bauteile am Tag |
| Groq | ja | 8 000 Token je Minute: zu wenig für die Recherche-Anfragen |
| Cloudflare Workers AI | ja, kleines Tageskontingent | kein Modell mit Bild und Schema zugleich |
| NVIDIA (build.nvidia.com) | ja, nur zum Ausprobieren | Grenzen und Schema-Unterstützung nicht belegt |
| Cerebras, Mistral, Hugging Face, GitHub Models | nein (Guthaben mit Ablauf, kein freier Zugang oder eingestellt) | – |

**Stand: Bauteilbild (0.14.0, D40, Auftrag von Lukas vom 2026-12-25)**

Lukas möchte ein Bild je Bauteil, „damit man das Objekt schneller erkennen kann“.

- **Wo es zu sehen ist:** klein (56 Pixel) links in jeder Karte der Trefferliste, groß oben
  auf der Bauteilseite (Antippen öffnet das Bild), beim Prüfen eines Vorschlags mit dem
  Vermerk „wird das Bauteilbild“. Hat in einer Trefferliste kein Bauteil ein Bild, entfällt
  der Platz; sonst bleibt er bei Bauteilen ohne Bild leer, damit die Texte untereinander
  stehen. Die Bilder der Liste lädt der Browser erst, wenn sie ins Bild kommen.
- **Welches Bild es ist, bestimmen die Dateinamen** im Bauteil-Ordner (`images.py`), keine
  Angabe in `part.yaml` und keine Spalte im Index:
  1. ein Bild mit dem Namen `bild.<jpg|jpeg|png|webp|gif>`, zuerst in `images/`,
  2. sonst das erste Bild in `images/` (sortiert wie beschriftet: `foto-2` vor `foto-10`),
  3. sonst das erste Bild irgendwo im Ordner.
  So lässt es sich auch im Explorer festlegen: die Datei `bild.jpg` nennen. SVG zählt nicht
  (kann Skripte enthalten).
- **Woher es kommt:**
  - **Mouser:** Wird ein Treffer übernommen (von selbst oder durch „Übernehmen“), lädt das
    Programm sein Produktbild als `images/bild.<Endung>` in den Vorschlag (Herkunft „von
    Mouser“). Wählt Lukas einen anderen Treffer, wird es ersetzt. Ein Bild, das nicht von
    Mouser stammt, bleibt. Lädt es nicht, hält das nichts auf. Die Schnittstelle liefert nur
    ein kleines Bild (150 × 150 Pixel); größere Fassungen ließen sich am 2026-12-25 nicht
    abrufen.
  - **Eigenes Foto:** Die Fotos aus „Foto als Eingabe“ kommen beim Speichern nach `images/`
    (`foto-1.jpg` …). Gibt es kein `bild.*`, ist das erste Foto das Bauteilbild. Kommt bei
    einem Foto-Vorschlag ein Produktbild von Mouser dazu, geht dieses vor: Das Foto zeigt oft
    nur das Etikett der Tüte.
  - **Nachträglich:** Auf der Bauteilseite steht unter „Dateien hinzufügen“ der Knopf „Foto
    aufnehmen“ (Kamera des Handys; die Seite verkleinert das Foto wie bei Vorschlägen und
    lädt es hoch). Jede hochgeladene Bilddatei geht genauso.
- **Festlegen:** In der Dateiliste der Bauteilseite hat jedes andere Bild den Knopf „Als
  Bild“. Das gewählte Bild heißt danach `images/bild.<Endung>`; das bisherige wird nicht
  überschrieben, sondern heißt dann `foto-<n>.<Endung>` (`images.set_main_image`). CLI:
  `lager part image <Bezeichnung> [Datei]`; API: `PUT /api/v1/parts/{part}/image`. Das
  Bauteil nennt sein Bild im Feld `image` (API, `--json`); `lager part show` zeigt es als
  `bild`.
- **Bewusst so:** keine verkleinerten Fassungen auf dem Server (dafür wäre ein zusätzliches
  Paket nötig); Fotos sind vom Browser schon auf 1600 Pixel verkleinert. Keine Bilder in der
  Auswahlliste von Mouser (das Handy müsste sie dort abrufen). Die Recherche im Netz sucht
  keine Bilder. Produktbilder sind fremde Bilder: Sie gehören ins eigene Lager, nicht ins
  öffentliche Repository (wie fremde Datenblätter).
- **Geprüft:** mit Attrappen in den Tests; mit echtem Mouser im Wegwerf-Lager bei 375 px
  (NE555P: Produktbild geladen, nach dem Speichern in Trefferliste und Bauteilseite; Foto
  über „Foto aufnehmen“ hochgeladen und mit „Als Bild“ zum Bauteilbild gemacht).

**Stand: Lagerfach gleich mitgeben, erneut vorbereiten ohne Mouser (0.13.0, D39, Wünsche von Lukas vom 2026-12-25)**

Zwei Anmerkungen von Lukas nach der ersten Nutzung:

- **Lagerfach gleich mitgeben:** Im Kasten „Automatisch ergänzen“ steht unter dem Suchbegriff
  das Feld „Lagerfach (optional)“; in der Foto-Ablage steht dasselbe Feld zwischen den
  Vorschaubildern und den Knöpfen (ein im Textformular schon eingetragenes Fach wird
  übernommen). Das Fach steht als `location` im Vorschlag, erscheint in der Liste der
  Vorschläge und ist beim Prüfen schon im Formular eingetragen; ändern lässt es sich dort
  weiter. Es ist eine Angabe von Lukas, kein Vorschlag: keine Herkunft, keine Stufe fasst es
  an. CLI: `lager draft new … -l <Fach>`; `lager draft save` übernimmt es, wenn `--location`
  fehlt. API: `location` in `POST /api/v1/drafts` und als Formularfeld in
  `POST /api/v1/drafts/photo`.
- **Erneut vorbereiten ohne Mouser:** Passt ein Vorschlag nicht (falscher Treffer bei Mouser,
  dürftige Händlerangaben), steht neben „Erneut vorbereiten“ der Knopf „ohne Mouser“. Er
  fängt von vorn an: Es entsteht ein neuer Vorschlag mit `skip: [mouser]`, Fotos und
  Lagerfach kommen mit, der alte wandert samt allem Geladenen in den Papierkorb
  (`drafts.restart`). Hat die KI den Suchbegriff aus den Fotos gelesen, liest sie die Fotos
  noch einmal; ein getippter oder von Hand berichtigter Suchbegriff bleibt. Die Mouser-Stufe
  fragt dann nicht an; die Recherche sucht Datenblatt, Hersteller und Beschreibung im Netz,
  die KI füllt den Rest vor. Die Kennzeichnung bleibt ehrlich: Belegtes trägt „Quelle“,
  alles andere „Vorschlag der KI, ohne Beleg“.
- **Zurück:** Bei einem Vorschlag ohne Mouser heißen die Knöpfe „Erneut mit Mouser“ und
  „ohne Mouser“; beide fangen von vorn an. „Erneut vorbereiten“ bei einem normalen Vorschlag
  bleibt, wie es war (dieselben Stufen am selben Vorschlag). Der Knopf „ohne Mouser“
  erscheint nur, wenn Mouser eingerichtet ist.
- **Erste Fassung verworfen (Lukas, 2026-12-25):** ein Häkchen „Mouser überspringen“ im
  Formular „Mit einem anderen Suchbegriff neu suchen“. Lukas wollte es als Knopf neben
  „Erneut vorbereiten“, und der Versuch sollte wieder beim Foto anfangen.
- **CLI:** `lager draft retry <ID> --ohne-mouser` (ohne Suchbegriff: von vorn wie der Knopf;
  mit Suchbegriff: neuer Suchbegriff, wahlweise ohne Mouser). **API:**
  `POST /api/v1/drafts/{id}/restart` mit `skip: ["mouser"]`; `skip` gibt es auch in
  `POST /api/v1/drafts/{id}/retry`.
- **Bewusst so:** Beim ersten Erstellen gibt es keinen Knopf „ohne Mouser“ (Lukas wollte ihn
  für den zweiten Versuch); überspringen lässt sich nur Mouser, nicht die Recherche oder die
  KI. Ein neuer Suchbegriff auf der Seite sucht wieder mit Mouser.
- **Geprüft:** mit Attrappen in den Tests; im Browser bei 375 px die Felder und die Ablage
  (Wegwerf-Lager) und die beiden Knöpfe mit echtem Mouser (`--mouser`: NE555P übernommen,
  nach „ohne Mouser“ ein neuer Vorschlag ohne Händlerwerte, Lagerfach erhalten). Ein Lauf
  mit echtem Modell und Foto steht aus.

**Stand: „Gibt es schon im Lager“ und größeres Notizen-Feld (0.11.0, D37, Wunsch von Lukas vom 2026-12-23)**

- **Wunsch:** Beim Anlegen (von Hand oder über einen Vorschlag, auch per Foto) soll das
  Programm sagen, wenn es das Bauteil schon gibt, damit sich Bauteile nicht doppeln.
- **Prüfung** (`search.find_existing`, `search.existing_for`): Verglichen werden die
  Bezeichnung, die Aliase und bei einem Vorschlag die Eingabe samt ihrer Wörter, die wie eine
  Bestellnummer aussehen, ohne Rücksicht auf Groß/Klein, Leer- und Trennzeichen („IRLZ 44N“ =
  „irlz44n“). Drei Arten von Treffern: gleiche Bezeichnung, trägt diesen Alias, ähnliche
  Bezeichnung (beginnt gleich, ab fünf Zeichen: IRF540 und IRF540N).
- **Wo es steht:** unter dem Feld „Bezeichnung“ (beim Laden und beim Tippen nachgeladen,
  `/neu/vorhanden`), mit Link, Fach und Menge des vorhandenen Bauteils; in der Liste der
  Vorschläge („gibt es schon: …“); als Meldung gleich nach „Vorschlag erstellen“; in
  `lager draft show`; über `GET /api/v1/existing`.
- **Schutz:** Gibt es das Bauteil unter derselben Bezeichnung oder als Alias, legen Seite und
  CLI es nur mit dem Häkchen „Es ist ein anderes Bauteil: trotzdem anlegen“ bzw. `--trotzdem`
  an. Dieselbe Bezeichnung geht auch dann nicht (sie ist der Ordnername, D11). Ähnliche
  Bezeichnungen sind nur ein Hinweis. `POST /api/v1/parts` prüft bewusst nicht; wer die API
  nutzt, fragt vorher `/api/v1/existing`.
- **Notizen-Feld:** so hoch wie sein Inhalt (6 bis 30 Zeilen, gerechnet mit rund 40 Zeichen
  je Zeile; Browser, die es können, passen die Höhe beim Tippen an). Auf der Bauteilseite
  bleiben die Zeilenumbrüche der Notizen erhalten.

## 7. Architektur (Zielbild)

```
 Browser ─────► Web UI (Jinja2 + HTMX)
                      │
 AI-Agent ─────► MCP-Server ─┐
                             ▼
                      REST-API (FastAPI, OpenAPI/Swagger)
                             │
 CLI ───────────► CORE: Index, Dateien, Kategorien, Buchungen
                             │
                ┌────────────┴────────────┐
                ▼                         ▼
          SQLite (Index ab 0.2,  Ordnerstruktur (Quelle der
          movements ab 5)        Wahrheit: part.yaml + Dateien)
```

Schnittstellen:

- **REST** (Phase 2): `/api/v1/…` + OpenAPI + Swagger-UI
- **CLI** (Grundgerüst fertig in 0.1): `lager …` — jeder Befehl mit `--json`
- **Web** (Phase 2): zuerst fürs Handy gestaltet — Suche, Kategorie-Browse, Bauteilseite,
  Datenblatt öffnen. Das ist zugleich die mobile App (D8).
- **QR** (Phase 3a, §6c): `http://<name>:<port>/p/<Bezeichnung>` — jede Handy-Kamera öffnet die Seite
- **MCP** (Phase 4, jetzt Schritt 7 von §6d): Tools `search_parts, get_part, create_part, …` für die Datenpflege
  durch lokale Agenten

### Stand des Servers (2026-11-26)

Start: `lager serve` (Adresse und Port aus `config.yaml`, Standard `127.0.0.1:8080`).
Für das Handy im WLAN: `lager serve --host 0.0.0.0`, dann am Handy `http://<name-oder-IP-des-PCs>:8080`.
Nach einem Update des Programms den Server neu starten.

| Adresse | Zweck |
|---|---|
| `/` | Suche, Kategorien, Trefferliste; Knopf „PDF“ öffnet das Datenblatt direkt |
| `/p/<Bezeichnung>` | Bauteilseite: Datenblätter, Angaben, weitere Dateien (je mit „✕“ zum Löschen), QR-Code, „Dateien hinzufügen“. Eine alte Bezeichnung leitet auf die neue weiter. |
| `/neu` | Formular „Neues Bauteil“, auf Wunsch mit neuer Kategorie, Unterkategorie und Dateien |
| `/p/<Bezeichnung>/bearbeiten` | Angaben ändern, in andere Kategorie oder Unterkategorie verschieben |
| `/p/<Bezeichnung>/umbenennen` | Bezeichnung ändern; die alte wird Alias |
| `/p/<Bezeichnung>/loeschen` | Rückfrage vor dem Löschen; `POST` mit `sicher=1` löscht |
| `POST /p/<Bezeichnung>/dateien/loeschen` | Datei in den Papierkorb (Knopf „✕“) |
| `/papierkorb` | Inhalt des Papierkorbs; `POST /papierkorb/wiederherstellen` holt einen Eintrag zurück, `POST /papierkorb/oeffnen` öffnet den Ordner im Explorer (nur am Server-PC) |
| `/etiketten` | QR-Etiketten auswählen, ansehen und drucken; `POST /etiketten/adresse` merkt die Adresse (§6c) |
| `/suche?q=…` | nur die Trefferliste; `static/app.js` lädt sie beim Tippen im Suchfeld nach |
| `/anmelden`, `POST /abmelden` | Anmelden im Browser, wenn ein `write_token` gesetzt ist |
| `/files/<pfad wie im Lager-Ordner>` | Datei ausliefern; PDF und Bilder öffnet der Browser, alles andere wird geladen |
| Fußbereich der Startseite (seit 0.17.0 nur dort, D43) | Zahl der Bauteile und Dateien, Zeitpunkt des Einlesens, Lager-Ordner, Link „Papierkorb“ mit Zahl der Einträge, „Ordner neu einlesen“, „Lager-Ordner ändern“ mit „Ordner auswählen …“ |
| `POST /einstellungen/lager-ordner`, `POST /einstellungen/ordner-waehlen` | Lager-Ordner umstellen; Ordner-Auswahlfenster am Server-PC öffnen (D21) |
| `/api/v1/parts?q=…`, `/api/v1/parts/<Bezeichnung>` | Suche und Bauteil als JSON |
| `POST /api/v1/parts`, `POST /api/v1/parts/<Bezeichnung>/files`, `POST /api/v1/categories` | Bauteil anlegen (auch mit `subcategory`), Dateien hochladen, Kategorie anlegen |
| `PATCH /api/v1/parts/<Bezeichnung>` | Angaben ändern; `part` benennt um, `category` und `subcategory` verschieben; nur mitgeschickte Felder werden gesetzt |
| `DELETE /api/v1/parts/<Bezeichnung>`, `DELETE /api/v1/parts/<Bezeichnung>/files/<pfad>` | Bauteil oder Datei in den Papierkorb |
| `/api/v1/trash`, `POST /api/v1/trash/<ID>/restore` | Inhalt des Papierkorbs; Eintrag zurückholen (404 = unbekannt, 409 = geht nicht, mit Grund) |
| `/api/v1/categories`, `/api/v1/index`, `/api/v1/health` | Kategorien mit Unterkategorien, Zustand des Index, Lebenszeichen |
| `POST /api/v1/index/rebuild` | Ordner neu einlesen |
| `/docs`, `/openapi.json` | API-Beschreibung, von FastAPI erzeugt |

**„Ordner neu einlesen“** baut den Such-Index aus den Ordnern neu auf (§6a). Nötig ist das nur,
wenn Dateien oder Ordner am Programm vorbei geändert wurden, etwa im Explorer. Danach zeigt
die Seite eine Rückmeldung: wie viele Bauteile, Dateien und Kategorien gefunden wurden, wie
lange es gedauert hat, und welche Hinweise es gab (z. B. eine unlesbare `part.yaml`).

**„Lager-Ordner ändern“** stellt den laufenden Server auf einen anderen Ordner um und trägt
ihn in die `config.yaml` ein; deren Kommentare bleiben erhalten. Mit Häkchen wird in einem
leeren oder neuen Ordner ein Lager angelegt. Ein Ordner mit fremdem Inhalt wird nie verändert.

**„Im Explorer öffnen“** auf der Seite „Papierkorb“ öffnet dessen Ordner am Server-PC.
Windows lässt ein Programm im Hintergrund kein Fenster vor den Browser holen; das neue
Explorer-Fenster liegt deshalb oft dahinter und ist über die Taskleiste zu erreichen. Die
Meldung sagt das.

**„Ordner auswählen …“ (D21)** öffnet das Ordner-Auswahlfenster des Betriebssystems, unter
Windows das des Explorers. Ein Browser verrät einer Webseite keinen vollständigen Ordnerpfad;
deshalb öffnet der Server das Fenster, der ja auf demselben PC läuft. Der gewählte Pfad steht
danach im Eingabefeld, umgestellt wird erst mit „Übernehmen“. Das Fenster läuft als eigener
kleiner Prozess (`python -m lager.folder_dialog`, tkinter) und liegt über den anderen
Fenstern. Fehlt tkinter oder ein Bildschirm (Server ohne Oberfläche), meldet die Seite das
und der Pfad wird eingetippt. Den Knopf gibt es nur mit JavaScript und nur am Server-PC.

Schutz (D13):

- **Lager-Ordner ändern, das Ordner-Auswahlfenster, „Im Explorer öffnen“ und „Adresse merken“
  gehen nur an dem PC, auf dem der Server läuft** (Aufruf über `127.0.0.1` oder `localhost`). Andere Geräte sehen
  den Pfad nur.
- **Ohne `write_token`** darf jedes Gerät im WLAN Bauteile anlegen, ändern, umbenennen und
  löschen, Dateien hochladen und löschen, aus dem Papierkorb zurückholen und neu einlesen. Das
  ist für das private Netz so gewollt; gelöscht wird dabei nur in den Papierkorb (D19).
- **Mit `write_token`** verlangen alle schreibenden Aufrufe das Kopffeld `X-Lager-Token` (API)
  oder eine Anmeldung im Browser (D14): Unter `/anmelden` gibt man den Token einmal ein, der
  Browser merkt ihn sich 30 Tage als Cookie. Ohne Anmeldung blenden die Seiten die
  Schreib-Funktionen aus. Ohne HTTPS geht der Token unverschlüsselt durchs WLAN.
- **SVG-Dateien** werden nicht im Browser geöffnet, sondern geladen, weil sie Skripte enthalten können.

- Ausgeliefert werden nur Dateien, die im Index stehen. Andere Pfade ergeben „nicht gefunden“.
- CLI (`--json`) und API geben dieselben Daten aus (D10): Datensätze mit den englischen
  Feldnamen aus Schema und `part.yaml` (`part`, `name`, `files`, …), Rahmenfelder wie in der
  bisherigen CLI auf Deutsch (`suche`, `anzahl`, `treffer`, `teile`, `warnungen`).
- Die Seiten kommen ohne zusätzliche Bibliothek aus (kein HTMX): Ein kleines Skript
  (`static/app.js`) lädt die Trefferliste beim Tippen nach, zeigt nur die Unterkategorien
  der gewählten Kategorie, lädt Dateien gleich nach der Auswahl mit Fortschrittsbalken hoch,
  fragt vor dem Löschen einer Datei nach und öffnet das Ordner-Auswahlfenster. Ohne
  JavaScript geht alles Wesentliche weiter über normale Formulare und Knöpfe.
- Noch nicht enthalten: Kategorien und Unterkategorien im Web umbenennen oder löschen (das
  geht mit `lager category remove` oder im Explorer, danach neu einlesen), den Papierkorb im
  Programm endgültig leeren (bewusst nur im Explorer), HTTPS.

### Mobile App = Web-Oberfläche (D8)

Die mobile App ist die Web-Oberfläche des Servers, zuerst fürs Handy gestaltet. Es gibt
keine eigene Android- oder iOS-App.

- Handy und PC nutzen dieselbe Seite; es gibt nur einen Code.
- Kein App-Store, keine App-Werkzeuge: Das Handy öffnet die Adresse des Servers im WLAN.
- PDFs öffnet der Handy-Browser direkt.
- Ein QR-Etikett enthält nur die Adresse der Bauteilseite; die normale Kamera-App öffnet sie.

Einschränkung: Ein Kamera-Scanner innerhalb der Seite und das Installieren auf dem
Startbildschirm (PWA) verlangen im Browser eine verschlüsselte Verbindung (HTTPS). Im
reinen WLAN-Betrieb ohne HTTPS geht beides nicht; das Scannen mit der normalen Kamera-App
funktioniert trotzdem. HTTPS ist deshalb ein eigener, späterer Schritt in Phase 3.
Falls später doch eine echte App gewünscht ist, lässt sich die Web-Oberfläche in eine
App-Hülle einbetten.

### Was MCP ist

MCP („Model Context Protocol“) ist ein offener Standard, über den ein KI-Assistent wie
LM Studio feste Funktionen eines anderen Programms aufrufen kann. Für das Lager ist das
ein kleines Zusatzprogramm mit Funktionen wie „Bauteil suchen“ oder „Bauteil anlegen“.
Der Agent kann dann nur tun, was diese Funktionen erlauben, und die Eingaben werden
geprüft. Ein Agent mit Terminalzugriff kann dasselbe schon über die CLI mit `--json`.

## 8. Technologie-Entscheidung

**Entscheidung D1: Python 3.11+ (Typer, PyYAML; später FastAPI, SQLite, Jinja2+HTMX).**
Von Lukas am 2026-11-12 bestätigt, nach einer zweiten Prüfung von C++.

C++ wurde geprüft und verworfen:

| Kriterium | Python | C++ |
|---|---|---|
| Laufzeit | venv nötig (oder PyInstaller) | keine, Single-Binary |
| Entwicklungsgeschwindigkeit | hoch | ~3–5× langsamer |
| Web/API | FastAPI + OpenAPI aus der Box | Crow/httplib, OpenAPI selbst bauen |
| YAML/JSON | PyYAML, stdlib | yaml-cpp, nlohmann/json (extern) |
| SQLite | stdlib | Amalgamation einbinden |
| QR-Etiketten | segno, Druck über den Browser | qrcodegen, PDF-Bibliothek extra |
| MCP-Server | fertige SDKs | JSON-RPC selbst implementieren |
| Wartbarkeit durch AI-Agenten | sehr gut (viel Trainingsmaterial) | schlechter (mehr Boilerplate) |
| Performance | für 10³–10⁶ Teile völlig ausreichend | Overkill |

C++ ist machbar (Crow + SQLite + yaml-cpp + qrcodegen) und brächte ein Single-Binary,
kostet aber deutlich Entwicklungsaufwand und erschwert genau die Punkte, die im
Vordergrund stehen: Erweiterbarkeit und AI-Pflege. Alle Dateiformate (Ordner, YAML,
SQLite) sind sprachunabhängig — bei einem späteren Wechsel würde nur `src/` neu
geschrieben, die Daten nicht.

Ergänzungen aus der zweiten Prüfung (2026-11-12):

- Für C++ gibt es kein offizielles MCP-SDK, nur Community-Bibliotheken.
- OpenAPI aus dem Code erzeugt in C++ nur oatpp; sonst wird die Beschreibung von Hand gepflegt.
- Umlaute unter Windows (Pfade, Konsole, Argumente) müssen in C++ von Hand auf UTF-8 gebracht werden.
- Der Entwicklungsrechner ist nicht schwach (Ryzen 9, 31 GB RAM). Die Leistung der Hardware
  ist kein Argument für oder gegen eine der beiden Sprachen.
- Lokale Agenten (LM Studio) pflegen künftig nur die Daten über CLI/MCP, nicht den Code.

### Sprachneutrale Datenhaltung (D6)

Python ist die Sprache des Programms, nicht der Daten. Für alles, was auf der Platte
landet oder über eine Schnittstelle geht, gilt:

- **SQLite-Schema als reines SQL** in einer eigenen Datei (`schema.sql`), nicht aus einem
  ORM erzeugt. Keine ORM-Hilfstabellen.
- **Nur Standardtypen:** `TEXT` (UTF-8), `INTEGER`, `REAL`. Zeitpunkte als ISO-8601-Text
  in UTC (`2026-11-12T14:03:00Z`), Wahrheitswerte als `0`/`1`.
- **Listen** (Aliase, Tags) als eigene Tabellen. Keine serialisierten Python-Objekte:
  kein `pickle`, kein `repr()`.
- **Schema-Version** in `PRAGMA user_version`; Schemaänderungen als nummerierte `.sql`-Dateien.
- **Regeln in der Datenbank**, wo möglich (`NOT NULL`, `CHECK`, `FOREIGN KEY`), damit sie
  auch für andere Programme gelten.
- **YAML ohne sprachspezifische Tags** (nur `safe_load`/`safe_dump`), JSON nach Standard.
- **Volltextsuche**, falls nötig, über das in SQLite eingebaute FTS5.

Prüfstein: Die Datenbank muss sich mit dem `sqlite3`-Kommandozeilenprogramm oder einem
beliebigen SQLite-Browser vollständig lesen und sinnvoll bearbeiten lassen.

## 9. Linux-Kompatibilität (von Tag 1)

- `pathlib` für alle Pfade
- Bezeichnungen und Unterkategorien werden ohne Rücksicht auf Groß-/Kleinschreibung
  verglichen und sind so eindeutig; auf einem Dateisystem, das Groß und Klein unterscheidet,
  entstehen deshalb keine zwei Ordner, die sich nur darin unterscheiden
- Namen, die nur unter Linux gingen (z. B. mit `:` oder `?`), werden abgelehnt, damit das
  Lager zwischen Windows und Linux verschiebbar bleibt
- keine Windows-APIs; SQLite/YAML/FastAPI plattformunabhängig
- Das Ordner-Auswahlfenster braucht tkinter und einen Bildschirm; ohne beides bleibt das
  Eintippen des Pfads (§7)
- Root-Pfad pro System neu setzen (`lager root set`)

## 10. Roadmap

| Phase | Inhalt | Status |
|---|---|---|
| 0.1 | Konfiguration, bewegbarer Root, Auto-Erkennung, Kategorien, part.yaml, CLI-Grundgerüst, Tests | ✅ |
| 0.2 | SQLite-Index über Bauteile und ihre Dateien (Datenblätter) + `lager index rebuild` | ✅ |
| 1 | Suche und Datenblätter in der CLI: Bauteil suchen, Dateien anzeigen, neues Datenblatt einem Bauteil zuordnen | ✅ `part search` (auch in Dateinamen), `part attach`, `part open` (§6a, §6b) |
| 2 | REST-API (FastAPI, OpenAPI) + Web-Oberfläche fürs Handy: Suche → Bauteilseite → PDF öffnen | ✅ Suche (auch beim Tippen), Bauteilseite, Dateien, Bauteil anlegen und bearbeiten, Dateien hochladen, Lager-Ordner ändern, Rückmeldung beim Einlesen, Anmelden bei Schreibschutz. Von Lukas am Handy geprüft (2026-11-13): Seiten und PDF öffnen funktionieren |
| 3a | QR-Etiketten: erzeugen, auf A4 drucken, mit dem Handy lesen; Adresse als Name statt IP | ✅ Seite `/etiketten`, QR-Code auf der Bauteilseite, `lager qr url`, `lager qr make` (§6c). Von Lukas geprüft (2026-11-13): Das Handy liest den Code und öffnet das Bauteil |
| – | Verwalten (Wünsche aus dem ersten größeren Test, 2026-11-14) | ✅ Bezeichnungen mit Leerzeichen und Kleinbuchstaben, Unterkategorien, Umbenennen, Verschieben, Bauteile und Dateien löschen (Papierkorb), Hochladen gleich nach der Auswahl mit Fortschritt, Ordner-Auswahlfenster für den Lager-Ordner (§6b, §7) |
| – | Rückmeldung zu 0.6.0 (2026-11-26) | ✅ Bauteilseite mit drei eigenen Knöpfen (Bearbeiten, Umbenennen, Löschen) und eigenen Seiten, Papierkorb als Seite mit Wiederherstellen, `config.yaml` nur noch lokal mit Vorlage `config.example.yaml` (0.7.0) |
| A | Automatisch ergänzen: Vorschlag aus Mouser, KiCad-Bibliothek und lokaler KI-Recherche, Prüfseite, Foto als Eingabe (§6d) | in Arbeit: Schritt 0 Modelle getestet (2026-11-27); Schritt 1 Grundgerüst „Vorschlag“ ✅ (0.8.0); Schritt 2 Mouser ✅ (0.10.0, mit echtem Schlüssel geprüft; DigiKey später); Schritt 3 Hinweise der KI mit Modellauswahl ✅ (0.9.0); Schritt 5 Recherche über SearXNG ✅ (0.9.0–0.9.2, SearXNG in Betrieb); KI füllt vor ✅ (0.9.2); Schritt 6 Foto als Eingabe ✅ (0.11.0, mit echtem Modell und nachgebautem Etikett geprüft); offen: Schritt 4 KiCad/3D, Schritt 7 MCP |
| – | Wünsche vom 2026-12-23 | ✅ Hinweis „gibt es schon im Lager“ beim Anlegen und bei Vorschlägen, größeres Notizen-Feld (0.11.0, D37); Suche nach Lagerfach mit Seite „Lagerfächer“, Foto-Ablage ohne Wartezeit und kompakter (0.12.0, D38) |
| – | Wünsche vom 2026-12-25 | ✅ Lagerfach beim Erstellen eines Vorschlags mitgeben; „Erneut vorbereiten ohne Mouser“, bei Fotos ab dem Foto (0.13.0, D39) |
| – | Bauteilbild (Wunsch vom 2026-12-23, Auftrag vom 2026-12-25) | ✅ Bild in Trefferliste und Bauteilseite, Produktbild von Mouser, eigene Fotos, „Als Bild“ festlegen (0.14.0, D40) |
| – | Cloud-Modell als KI (Auftrag vom 2026-12-25) | ✅ Gemini wählbar neben LM Studio, die lokale KI springt bei erreichtem Limit ein (0.15.0, D41); alle fünf KI-Aufgaben mit echtem Gemini geprüft, ein erreichtes Tageslimit noch nicht |
| – | Bauteil neu verarbeiten (Wunsch vom 2026-12-25) | ✅ Knopf „Neu ergänzen“ auf der Bauteilseite, Vorschlag für das vorhandene Bauteil, „Bauteil aktualisieren“ (0.16.0, D42) |
| 3b | HTTPS mit Kamera-Scanner in der Seite und Startbildschirm (PWA) | offen |
| 4 | MCP-Server für die Datenpflege durch lokale Agenten | geht in Schritt 7 von §6d auf |
| 5 | Mengen ein- und ausbuchen mit Verlauf (`movements`) | offen |
| 6 | Linux-Härtung, Packaging, Backup | offen |

Die Reihenfolge folgt den Prioritäten aus §1 und wurde am 2026-11-12 neu geordnet (D7).
Vorher standen Mengenbuchungen und MCP vor der Handy-Nutzung.

### Ideen für später (noch nicht eingeplant)

Zwei Wünsche von Lukas vom 2026-11-12, mit einer ersten Einschätzung, und einer vom
2026-12-23. A ist inzwischen eingeplant (§6d); über B und C ist noch nicht entschieden.

**A. Bauteil automatisch ergänzen lassen.** Seit 2026-11-26 eingeplant, siehe §6d und D25.
Die erste Einschätzung (Stufen A1 bis A3) ist dort aufgegangen: A1 entspricht der Mouser-Stufe,
A2 der KI-Stufe mit Belegprüfung, A3 der Recherche für Teile ohne Treffer.

**B. KiCad-Dateien als Bibliothek bereitstellen.** Die im Lager abgelegten Footprints und
Symbole erscheinen direkt in KiCad.

| Stufe | Inhalt | Aufwand |
|---|---|---|
| B1 | Ein Befehl sammelt alle `.kicad_mod` in einen Ordner `Lager.pretty` und alle Symbole in eine `Lager.kicad_sym`. Beide werden einmal in KiCad eingetragen; nach jedem Einlesen sind sie aktuell. | klein bis mittel |
| B2 | Pfade der 3D-Modelle in den Footprints auf das Lager umschreiben; Symbolfelder mit Datenblatt-Link, Hersteller und Lagerfach füllen. | mittel |
| B3 | Der Lager-Server als „HTTP-Bibliothek“ für KiCad: Bauteile erscheinen mit ihren Angaben im Symbol-Auswahlfenster. | mittel |

- B3 nutzt eine von KiCad vorgesehene Schnittstelle: KiCad fragt Kategorien und Bauteile
  über HTTP ab. Eine solche Bibliothek enthält selbst keine Symbole und Footprints, sondern
  verweist auf normale KiCad-Bibliotheken. B1 bleibt also die Grundlage, und je Bauteil muss
  hinterlegt sein, welches Symbol und welcher Footprint dazugehört (neue Felder in `part.yaml`).
- Offene Punkte: gleiche Dateinamen in mehreren Bauteilen (z. B. `TO-220.kicad_mod`),
  Zusammenführen mehrerer Symboldateien, getestete KiCad-Version.
- Empfehlung: B1 ist ein guter, abgeschlossener Schritt; B3 erst, wenn B1 läuft.

**C. Ein Bild je Bauteil** (Lukas, 2026-12-23). **Umgesetzt in 0.14.0**, siehe §6d „Stand:
Bauteilbild“ und D40.

## 11. Entscheidungsprotokoll

| ID | Datum | Entscheidung |
|---|---|---|
| D1 | 2026-11-09 | Tech-Stack Python (C++ geprüft, verworfen — Begründung s. o.) |
| D2 | 2026-11-11 | `lager_root` in `config.yaml`, Auto-Erkennung, validierte Struktur |
| D3 | 2026-11-11 | Kategorien in `categories.yaml`, anlegbar per CLI/Agent, nichts hardcodiert |
| D4 | 2026-11-11 | part.yaml-Schema v1 (s. o.); Kategorie kommt aus dem Pfad |
| D5 | 2026-11-11 | Ordner mit `_`/`.`-Präfix werden vom Scanner ignoriert |
| D1 | 2026-11-12 | Python von Lukas bestätigt (C++ ein zweites Mal geprüft, verworfen) |
| D6 | 2026-11-12 | Sprachneutrale Datenhaltung: Datenbank und Dateien ohne Python-Spezifisches (s. §8) |
| D7 | 2026-11-12 | Prioritäten: private Nutzung; Datenblätter finden und einlesen vor Mengen; Roadmap neu geordnet (s. §1, §10) |
| D8 | 2026-11-12 | Mobile App = Web-Oberfläche des Servers, zuerst fürs Handy gestaltet; keine eigene App (s. §7) |
| D9 | 2026-11-12 | Index in `<lager_root>/.lager/parts.db`; Neuaufbau in einer Transaktion; Warnungen statt Abbruch; Dateiarten einstellbar; IDs nicht stabil (s. §6a) |
| D10 | 2026-11-12 | CLI (`--json`) und REST-API geben dieselben Daten aus; Datensätze mit englischen Feldnamen, Rahmenfelder deutsch (s. §7) |
| D11 | 2026-11-12 | Die Bezeichnung eines Bauteils ist im ganzen Lager eindeutig, nicht nur je Kategorie (s. §6b) |
| D12 | 2026-11-12 | Aufgenommene Dateien werden nach Art einsortiert und überschreiben nie eine vorhandene Datei (s. §6b) |
| D13 | 2026-11-12 | Lager-Ordner im Web nur am Server-PC änderbar; übrige Schreibwege ohne `write_token` im WLAN offen (s. §7) |
| D14 | 2026-11-12 | Anmelden im Browser über den `write_token` als Cookie (30 Tage); Suche beim Tippen mit eigenem kleinem Skript statt HTMX (s. §7) |
| D15 | 2026-11-13 | QR-Etiketten: ein Etikett je Bauteil (nicht je Lagerfach); Druck über den Browser auf normales A4-Papier zum Ausschneiden; Größe beim Drucken wählbar; QR-Code mit dem Paket `segno` (von Lukas so gewählt, s. §6c) |
| D16 | 2026-11-13 | Adresse im QR-Code ist ein Name statt einer IP, gespeichert in `server.public_url`; das Programm schlägt einen auflösbaren Namen vor und prüft die Adresse vor dem Druck (s. §6c) |
| D17 | 2026-11-14 | Die Bezeichnung bleibt, wie sie eingegeben wurde (Groß/Klein, Leerzeichen, Umlaute). Erlaubt ist, was unter Windows und Linux ein Ordnername sein kann; Unzulässiges wird abgelehnt statt geändert (s. §3). Vorher: nur Großbuchstaben, Ziffern und `- _ . +` |
| D18 | 2026-11-14 | Unterkategorien sind Ordner in einer Kategorie; der Ordnername ist der Anzeigename; keine eigene Liste (s. §5) |
| D19 | 2026-11-14 | Löschen im Programm verschiebt in `<lager_root>/_papierkorb/`; endgültig gelöscht wird nur im Explorer (s. §6b) |
| D20 | 2026-11-14 | Umbenennen und Verschieben über das Programm; die alte Bezeichnung bleibt als Alias, und ihre Adresse leitet weiter, damit gedruckte QR-Etiketten gültig bleiben (s. §6b) |
| D21 | 2026-11-14 | Den Lager-Ordner wählt man im Auswahlfenster des Betriebssystems, das der Server am eigenen PC öffnet (eigener Prozess, tkinter); der Pfad wird erst mit „Übernehmen“ wirksam (s. §7) |
| D22 | 2026-11-26 | Der Papierkorb des Lagers hat eine eigene Seite (und `lager trash`): ansehen, wiederherstellen, im Explorer öffnen. Endgültig gelöscht wird weiter nur im Explorer. Anlass: Lukas hat den Ordner `_papierkorb` nicht gefunden (s. §6b) |
| D23 | 2026-11-26 | `config.yaml` steht nicht mehr in Git; eingecheckt ist die Vorlage `config.example.yaml`, aus der das Programm eine fehlende `config.yaml` beim ersten Speichern anlegt. Lukas: Die bisherige Konfiguration war nur zum Testen und enthält nichts Vertrauliches (s. §4) |
| D24 | 2026-11-26 | Bearbeiten, Umbenennen und Löschen sind drei eigene Knöpfe auf der Bauteilseite mit je eigener Seite; Löschen fragt auf einer eigenen Seite nach (statt Häkchen). Wunsch von Lukas (s. §6b) |
| D25 | 2026-11-26 | Plan „Automatisch ergänzen“: Vorschlag statt Eintrag; Mouser liefert die Daten, eine lokale KI (LM Studio) übersetzt nur Suchbegriffe und recherchiert die Lücken; jeder KI-Wert braucht einen Beleg, den das Programm prüft; Speichern nur durch Lukas; Meta Muse (Cloud) nicht, LM Studio Bionic optional über MCP. Von Lukas bestätigt (s. §6d) |
| D26 | 2026-11-27 | Grundgerüst „Vorschlag“: ein Vorschlag ist ein Ordner `_entwuerfe/<Zeitpunkt>/` mit `draft.yaml` (Werte mit Herkunft) und gefundenen Dateien; Zeitpunkt-Namen wie im Papierkorb. Verwerfen schiebt ihn in den Papierkorb (zurückholbar, wie D22), Speichern legt das Bauteil an und entfernt `draft.yaml`. Speichern nur auf der Seite und in der CLI, nicht über die API (D25: gespeichert wird nur von Lukas). Menge und Lagerfach gehören nicht in einen Vorschlag (s. §6d) |
| D27 | 2026-11-27 | Vorschläge werden im Hintergrund vorbereitet: Anlegen kehrt sofort zurück, ein Arbeiter-Thread im Server bearbeitet einen nach dem anderen (Stand queued/running/ready/failed in `draft.yaml`, Sperrdatei gegen doppelte Bearbeitung), die Liste auf `/neu` zeigt den Stand und lädt nach. Wunsch von Lukas, damit er viele Bauteile hintereinander eingeben kann (s. §6d) |
| D28 | 2026-11-27 | `style.css` und `app.js` mit `Cache-Control: no-cache` und Inhaltskennung in der Adresse (`?v=…`); Symbole tragen Größe und Strich auch am SVG. Anlass: Lukas' Browser nutzte nach dem Update auf 0.7.0 die alte `style.css`, die neuen Knöpfe sahen kaputt aus |
| D29 | 2026-11-27 | Nach dem Anlegen eines Bauteils (von Hand oder aus einem Vorschlag) und nach dem Wiederherstellen eines ganzen Bauteils aus dem Papierkorb geht es auf die Startseite, mit Meldung und Link „Zum Bauteil“. Eine wiederhergestellte Datei zeigt weiter die Seite ihres Bauteils, ein Vorschlag seine Prüfseite. Wunsch von Lukas |
| D30 | 2026-11-27 | Hinweise der KI (Schritt 3): Suchbegriffe und Einordnung vom lokalen Modell, gespeichert im Abschnitt `ai` von `draft.yaml`, angezeigt als Hinweis ohne Beleg; sie füllen keine Felder, Lukas übernimmt einzelne per Knopf. KI nicht eingerichtet = Hinweis, KI nicht erreichbar = Stand „Fehler“ mit „Erneut vorbereiten“. Anbindung nur mit der Standardbibliothek (`llm.py`), Denkstufe standardmäßig `low`. Mouser zurückgestellt; mehrere Händler als Quellen statt nur einer (Wunsch von Lukas, s. §6d „Datenquellen“) |
| D31 | 2026-11-27 | Modellauswahl für alle auf der Seite „KI und Websuche“ (und `lager ai use`), Standard Muse Glimmer; gespeichert in `config.yaml`, gilt sofort. Der Server lädt das Modell selbst über `lms` und wählt den Anteil auf der Grafikkarte nach dem freien Speicher (Reserve 2,5 GB, sonst weicht ein zu großer Anteil in langsamen Speicher aus); beim Wechsel wird das alte Modell entladen. Wunsch von Lukas |
| D32 | 2026-11-27 | Recherche im Netz über eine eigene SearXNG (Wunsch von Lukas): KI wählt nur Nummern aus der Trefferliste, Datenblatt als PDF in den Vorschlag, Werte nur mit Belegprüfung ohne KI, keine Abrufe ins eigene Netz, Fortschritt und Abbrechen. DigiKey später |
| D33 | 2026-11-29 | SearXNG läuft mit Docker auf Lukas' PC (nur 127.0.0.1:8888, Schlüssel lokal in `.env`); Einrichtung von WSL und Docker Desktop macht Lukas selbst. PDF-Leser `pypdf`: die Recherche liest das Datenblatt zuerst. Entscheidung von Lukas |
| D34 | 2026-11-29 | Die KI füllt Bezeichnung, Kategorie, Unterkategorie, Beschreibung, Hersteller und Aliase vor (Herkunft „Vorschlag der KI“, ohne Beleg, Warnfarbe); belegte Werte und Schnittstellen haben Vorrang. Notizen frei formuliert (technische Daten, Funktionsweise) mit Vermerk „KI-Zusammenfassung, ohne Gewähr“: einzige Ausnahme von „Nichts erfinden“. Festlegung von Lukas |
| D35 | 2026-12-23 | Mouser als Stufe zwischen den Suchbegriffen der KI und der Recherche (Auftrag von Lukas). Übernommen wird von selbst nur ein Teil, dessen Bestellnummer genau der Eingabe entspricht; ein Suchbegriff der KI oder die Stichwortsuche ergeben nur eine Auswahlliste, aus der Lukas einen Treffer übernimmt (gefiltert auf Treffer, in denen ein Suchbegriff als Ganzes vorkommt). Module und Standardbauteile werden nur genau gesucht. Die Recherche füllt danach nur die Lücken. Fehler bei Mouser halten einen Vorschlag nicht auf. Ohne Bilder, Preise und Bestand. Abweichung von der Folgerung vom 2026-12-04 (KI-Suchbegriff wählt vor): Vorschlag von Claude, Lukas kann sie umstellen lassen (s. §6d „Stand: Mouser“) |
| D36 | 2026-12-23 | Foto als Eingabe (Auftrag von Lukas): Knopf „Foto“ auf „Neues Bauteil“ neben „Vorschlag erstellen“; die Kamera-App des Handys nimmt auf, die Seite verkleinert und sendet. Der Vorschlag entstand in 0.11.0 fünf Sekunden nach dem Foto von selbst (seit 0.12.0 mit dem Knopf in der Ablage, D38); „Weiteres Foto“ nimmt bis zu vier auf (Verbindung der beiden Wünsche „von selbst“ und „mehr als ein Foto“: Vorschlag von Claude). Erste Stufe `photo.py`: Die KI liest die Beschriftung und bildet den Suchbegriff, Herkunft `photo` („aus dem Foto gelesen“, ohne Beleg). Ohne lesbare Bezeichnung endet das Vorbereiten dort. „Mit anderem Suchbegriff neu suchen“ legt einen neuen Vorschlag an und schiebt den alten in den Papierkorb. Die Fotos kommen beim Speichern zum Bauteil (s. §6d „Stand: Foto als Eingabe“) |
| D37 | 2026-12-23 | Doppelte Bauteile vermeiden (Wunsch von Lukas): Beim Anlegen und bei Vorschlägen zeigt das Programm Bauteile, die es unter derselben Bezeichnung oder einem Alias schon gibt (Schreibweise egal), dazu ähnliche als Hinweis. Seite und CLI legen bei einem sicheren Treffer nur mit ausdrücklichem „trotzdem“ an. Notizen-Feld so hoch wie sein Inhalt (s. §6d) |
| D38 | 2026-12-23 | Suche nach Lagerfach (Wunsch von Lukas): `fach` beschränkt die Suche auf ein Fach und alles darunter (A-03 enthält A-03-2, nicht A-031); Seite „Lagerfächer“ mit allen Fächern, Link vom Lagerfach der Bauteilseite, CLI `part search -l` und `location list`, API `parts?location=` und `/locations`. Ohne neues Feld und ohne Schema für Fächer. Dazu: Die Wartezeit von fünf Sekunden nach einem Foto entfällt, erstellt wird mit dem Knopf in der Ablage (Wunsch von Lukas, ändert D36) (s. §6a, §6d) |
| D39 | 2026-12-25 | Zwei Wünsche von Lukas nach der ersten Nutzung: (1) Beim Erstellen eines Vorschlags (getippt oder per Foto) lässt sich das Lagerfach gleich mitgeben; es steht als `location` im Vorschlag und beim Prüfen schon im Formular. (2) Neben „Erneut vorbereiten“ steht der Knopf „ohne Mouser“: Er fängt von vorn an (neuer Vorschlag mit `skip: [mouser]`, bei Fotos ab dem Lesen der Fotos, der alte in den Papierkorb); dann füllen Recherche und KI alle Felder, gekennzeichnet wie sonst. Nur Mouser lässt sich überspringen, und nur beim zweiten Versuch. Eine erste Fassung als Häkchen bei „Neu suchen“ hat Lukas verworfen (s. §6d) |
| D40 | 2026-12-25 | Bauteilbild (Auftrag von Lukas): ein Bild je Bauteil in der Trefferliste und oben auf der Bauteilseite. Welches es ist, bestimmen die Dateinamen im Bauteil-Ordner (`images/bild.*`, sonst das erste Bild in `images/`), nicht `part.yaml` oder der Index; festlegen heißt umbenennen, das bisherige Bild bleibt als `foto-<n>` erhalten. Quellen: das Produktbild von Mouser bei einem übernommenen Treffer, eigene Fotos (Vorschlag oder „Foto aufnehmen“ auf der Bauteilseite). Ohne verkleinerte Fassungen auf dem Server und ohne Bilder aus der Recherche (Vorschlag von Claude zu Regel und Quellen; s. §6d „Stand: Bauteilbild“) |
| D41 | 2026-12-25 | Gemini (Google, kostenloser Tarif) als wählbare zweite KI neben LM Studio (Auftrag von Lukas), direkt über `generateContent` ohne zusätzliches Paket. Ist eine Grenze erreicht (429) oder Gemini überlastet (503), macht Gemini Pause (Tageslimit: bis zum Tageswechsel bei Google) und die lokale KI übernimmt dieselbe Anfrage; danach geht es von selbst wieder an Gemini. Andere Fehler wechseln nicht. Vorher war am selben Tag Claude (Anthropic) mit Kostenwächter gebaut; Lukas hat das zurückbauen lassen (s. §6d) |
| D42 | 2026-12-25 | Vorhandenes Bauteil neu ergänzen (Wunsch von Lukas): Der Knopf „Neu ergänzen“ legt einen Vorschlag für das Bauteil an (`target`), der wie jeder andere vorbereitet und geprüft wird. Speichern aktualisiert das Bauteil statt eines neuen (`drafts.revise`): neue Werte gehen vor, Lagerfach, Menge und Ort bleiben, Aliase und Tags werden zusammengeführt, eigene Notizen bleiben; Dateien kommen dazu, nichts wird überschrieben; ein neues Bild wird das Bauteilbild, das bisherige bleibt. Am Bauteil ändert sich nichts vor dem Speichern (s. §6d) |
| D43 | 2026-12-25 | Prüfseite entschlackt (Wunsch von Lukas): Der Erklärkasten oben entfällt. Das aufklappbare „Falscher Suchbegriff? Mit einem anderen neu suchen“ entfällt; stattdessen führen „Erneut vorbereiten“ und „ohne Mouser“ auf eine kleine Seite mit dem Suchbegriff, und erst dort startet die Vorbereitung. Speichern, Verwerfen, „Erneut vorbereiten“ und „ohne Mouser“ stehen in einer Zeile am Ende der Seite. Der Fußteil (Stand, Lager-Ordner, Papierkorb, Einstellungen) steht nur noch unter der Startseite (s. §6d) |
| D44 | 2026-12-25 | Knopfzeile der Prüfseite als Symbole auf deckender Farbe (Wunsch von Lukas): ganz links rot die Mülltonne (verwerfen), gelb der links drehende Pfeil (erneut vorbereiten), gelb der durchgestrichene Einkaufswagen (ohne Mouser, ein Versuch), ganz rechts grün der Haken (anlegen bzw. aktualisieren). Keine Beschriftung; der Name steht in `aria-label` und `title` (s. §6d) |
| D45 | 2026-12-25 | Desktop-Layout (Wunsch von Lukas): ab 960 px ein Menü links mit „Startseite“ (`/start`), darunter „Lager“ (`/`) und „Einstellungen“ (`/einstellungen`). Die mobile Seite bleibt unverändert; deshalb zeigt `/` weiter das Lager. Am PC entfällt der Fußteil, sein Inhalt steht unter „Einstellungen“ (s. §6d) |
