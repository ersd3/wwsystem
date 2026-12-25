# HANDOVER — Bauteile-Lagersystem „Lager“

**Stand:** 2026-12-25, Version 0.18.0
**Zuletzt bearbeitet von:** Claude Fable 5.2 (Claude Code), vorher Claude Opus 5.5
**Vorgeschichte:** begonnen von einem lokalen LM-Studio-Agenten am 2026-11-11; die ganze Historie steht in Git.

Dieses Dokument beschreibt den aktuellen Zustand. Regeln und Befehle in Kurzform stehen in
[CLAUDE.md](CLAUDE.md), Konzept und Entscheidungen (D1–D45) in [KONZEPT.md](KONZEPT.md).

---

## 0. Einstieg für den nächsten Agenten

**Stand in Git:** Alles bis Version 0.18.0 (Symbol-Knöpfe auf der Prüfseite, Desktop-Layout
mit Menü links) ist committet und auf `main` gepusht.
**In Arbeit ist „Automatisch ergänzen“** (KONZEPT.md §6d, D25–D37). Fertig sind: das
Grundgerüst „Vorschlag“ (Vorbereiten im Hintergrund), die Hinweise der KI mit Modellauswahl
für alle (der Server lädt das Modell selbst, passend zum freien Grafikspeicher), Mouser als
Händler-Schnittstelle (genauer Treffer wird übernommen, sonst Auswahlliste), die Recherche
im Netz über SearXNG (läuft mit Docker auf Lukas' PC), das Vorausfüllen durch die KI und
das Foto als Eingabe (Knopf „Foto“ auf „Neues Bauteil“, die KI liest den Suchbegriff).
DigiKey kommt später. Was als Nächstes kommt, entscheidet Lukas (§9).

**In dieser Reihenfolge lesen:** `CLAUDE.md` (Regeln, Befehle, Stolpersteine), dieses Dokument,
dann von `KONZEPT.md` nur die Abschnitte, die zur Aufgabe gehören (§3 Ordner, §5 Kategorien,
§6a Index, §6b Verwalten, §6c Etiketten, §7 Server, §11 Entscheidungen).

**Die ersten Minuten:**

```bat
git status --short
.venv\Scripts\python.exe -m pytest tests -q
```

- `pytest` muss 736 bestandene Tests melden. Wenn nicht, zuerst das klären.
- `git status` zeigt zwei Einträge, die **absichtlich nicht eingecheckt** sind und so bleiben,
  bis Lukas entscheidet (§10): `lager/categories.yaml` (geändert) und `lager/microcontroller/`
  (neu). Nicht committen, nicht zurücksetzen, nicht löschen. Die `config.yaml` taucht nicht
  mehr auf: Sie steht seit 0.7.0 in `.gitignore` (D23).

**Drei Dinge, die hier leicht schiefgehen:**

1. **Die `config.yaml` im Projekt zeigt auf das Lager von Lukas** (laut Lukas derzeit ein
   Test-Lager, trotzdem seine Daten). Jeder schreibende
   `lager`-Befehl im Projektordner (`part new`, `part remove`, `part rename`, `category add` …)
   und jeder `lager serve` ändert also echte Daten. Zum Ausprobieren deshalb nur lesende
   Befehle nehmen (`status`, `part search`, `part show`, `index status`), sonst die Tests oder
   das Wegwerf-Lager aus `tools/demo_server.py` (§7a).
2. **Das Repository ist öffentlich.** Keine Rechnernamen, IP-Adressen, privaten Pfade, Tokens
   oder fremden Datenblätter in Code, Doku, Tests oder Commit-Nachrichten. Dateien einzeln
   vormerken (`git add <datei>`), nie `git add -A`.
3. **Vor jedem Commit fragen.** Zeigen, was geändert wurde, auf das Ja warten, dann committen
   und direkt auf `main` pushen.

**So wurde bisher gearbeitet** (hat sich bewährt): Kern in `src/lager/*.py` zuerst, mit Tests;
dann CLI und Server, die den Kern nur aufrufen; dann die Seiten; dann im Browser bei 375 px
ansehen und nachmessen; zuletzt `KONZEPT.md`, `HANDOVER.md` und `README.md` nachziehen. Bei
Unklarheit über Umfang oder Reihenfolge Lukas fragen statt raten.

**Was Lukas erwartet:** kurze, klare Antworten auf Deutsch; ehrlich gesagt, was geprüft ist
und was nicht; Entscheidungen, die er treffen muss, als konkrete Frage mit Vorschlag.

---

## 1. Worum es geht

Lukas verwaltet privat eine große Sammlung elektronischer Bauteile. Das System soll vor allem
**Datenblätter schnell finden und öffnen**, auch am Handy. Mengen sind nachrangig.

- Die **Ordnerstruktur ist die Quelle der Wahrheit**:
  `<lager_root>/<kategorie>/[<Unterkategorie>/]<Bezeichnung>/part.yaml` plus Dateien. Alles ist
  ohne das Programm im Explorer nutzbar.
- Ein **SQLite-Index** (`<lager_root>/.lager/parts.db`) ist daraus abgeleitet und dient der Suche.
- **CLI** (`lager`), **REST-API** und **Web-Seiten** nutzen denselben Kern und liefern dieselben Daten.
- **QR-Etiketten** an den Lagerplätzen öffnen am Handy die Seite des Bauteils.

## 2. Stand je Phase

| Phase | Inhalt | Stand |
|---|---|---|
| 0.1 | Konfiguration, beweglicher Lager-Ordner, Kategorien, `part.yaml`, CLI-Grundgerüst | fertig |
| 0.2 | SQLite-Index, `lager index rebuild` | fertig |
| 1 | Suche (auch in Dateinamen), Dateien aufnehmen, Datenblatt öffnen | fertig |
| 2 | Server: Suche (auch beim Tippen), Bauteilseite, Dateien, anlegen, bearbeiten, hochladen, Lager-Ordner ändern, Anmelden bei Schreibschutz | fertig; von Lukas am Handy geprüft |
| 3a | QR-Etiketten: Seite `/etiketten` (Druck auf A4), QR-Code auf der Bauteilseite, Adresse als Name, `lager qr url`, `lager qr make` | fertig; von Lukas geprüft: Das Handy liest den Code |
| – | Verwalten (0.6.0): freie Bezeichnungen, Unterkategorien, umbenennen, verschieben, löschen in den Papierkorb, Hochladen mit Fortschritt, Ordner-Auswahlfenster | fertig; von Lukas am PC ausprobiert: Umbenennen und Löschen gehen, den Papierkorb hat er nicht gefunden |
| – | Rückmeldung zu 0.6.0 (0.7.0): drei eigene Knöpfe mit neuem Design, eigene Seiten für Umbenennen und Löschen, Papierkorb-Seite mit Wiederherstellen, `config.yaml` lokal | fertig; von Lukas noch nicht ausprobiert |
| A | Automatisch ergänzen (KONZEPT.md §6d): Vorschlag aus Mouser, KiCad-Bibliothek und lokaler KI-Recherche, Prüfseite | in Arbeit: Grundgerüst „Vorschlag“ (0.8.0, von Lukas ausprobiert, Wünsche umgesetzt), Hinweise der KI mit Modellauswahl (0.9.0, mit echtem Modell geprüft), Recherche über SearXNG und Vorausfüllen durch die KI (0.9.0–0.9.2, mit echten Diensten geprüft) Mouser (0.10.0, mit echtem Schlüssel geprüft) und Foto als Eingabe (0.11.0, mit echtem Modell und nachgebautem Etikett geprüft) fertig; offen: Probe am echten Handy, KiCad/3D, MCP (§9) |
| – | Wünsche vom 2026-12-23 (0.11.0): Hinweis „gibt es schon im Lager“, größeres Notizen-Feld | fertig; von Lukas noch nicht ausprobiert |
| – | Wünsche vom 2026-12-23 (0.12.0): Suche nach Lagerfach (Seite „Lagerfächer“, `?fach=`), Foto-Ablage ohne Wartezeit und kompakter | fertig; von Lukas benutzt (Anmerkungen vom 2026-12-25 betrafen anderes) |
| – | Desktop-Layout: Menü links mit Startseite, Lager, Einstellungen; Handy unverändert (0.18.0, D45) | erste Fassung fertig, bei 1280 px und 375 px geprüft; Inhalt der Startseite ist ein Vorschlag, Lukas hat ihn noch nicht gesehen |
| – | Knopfzeile der Prüfseite als farbige Symbole (0.18.0, D44) | fertig; das Symbol für „ohne Mouser“ (durchgestrichener Einkaufswagen) ist ein Versuch |
| – | Prüfseite entschlackt: Erklärkasten weg, Suchbegriff über „Erneut vorbereiten“ / „ohne Mouser“, alle Knöpfe in einer Zeile am Seitenende; Fußteil nur auf der Startseite (0.17.0, D43) | fertig, im Wegwerf-Lager bei 375 px geprüft; von Lukas noch nicht ausprobiert |
| – | Vorhandenes Bauteil neu ergänzen: Knopf auf der Bauteilseite, Vorschlag, „Bauteil aktualisieren“ (0.16.0, D42) | fertig, mit echtem Mouser im Wegwerf-Lager geprüft; von Lukas noch nicht ausprobiert |
| – | Gemini als wählbare KI, die lokale KI springt bei erreichtem Limit ein (0.15.0, D41) | gebaut; alle fünf KI-Aufgaben mit echtem Gemini geprüft (Schlüssel von Lukas, 2026-12-25); ein erreichtes Tageslimit und der Wechsel auf das echte LM Studio sind noch nicht geprüft. Eine Fassung mit Claude war gebaut und ist auf Lukas' Wunsch wieder entfernt |
| – | Bauteilbild (0.14.0, D40): Bild in Trefferliste und Bauteilseite, Produktbild von Mouser, eigene Fotos, „Als Bild“ | fertig; von Lukas noch nicht ausprobiert |
| – | Wünsche vom 2026-12-25 (0.13.0): Lagerfach beim Erstellen eines Vorschlags mitgeben; Knopf „ohne Mouser“ neben „Erneut vorbereiten“ (fängt von vorn an, bei Fotos ab dem Foto) | fertig; die erste Fassung (Häkchen bei „Neu suchen“) hat Lukas verworfen; die jetzige hat er noch nicht ausprobiert |
| 3b | HTTPS mit Kamera-Scanner in der Seite und Startbildschirm | offen |
| 4 | MCP-Server für die Datenpflege durch lokale Agenten | offen |
| 5 | Mengen ein- und ausbuchen mit Verlauf | offen |
| 6 | Linux, Packaging, Backup | offen |

Zwei Ideen ohne festen Platz stehen in `KONZEPT.md` §10: (A) Bauteile automatisch ergänzen
lassen, (B) KiCad-Dateien als Bibliothek bereitstellen.

### Was in 0.5.0 bis 0.8.0 dazukam

- **0.5.0, QR-Etiketten (Phase 3a):** `labels.py`, Seite `/etiketten`, QR-Code auf der
  Bauteilseite, `server.public_url` mit Vorschlag und Prüfung, CLI-Gruppe `lager qr`.
- **0.6.0, Wünsche aus Lukas' erstem größeren Test:**
  - Bezeichnungen bleiben, wie sie eingegeben werden (Leerzeichen, Kleinbuchstaben; D17).
  - Unterkategorien beim Anlegen und Bearbeiten wählbar oder neu anlegbar (D18).
  - Bauteile umbenennen und verschieben; die alte Bezeichnung bleibt als Alias und ihre
    Adresse leitet weiter (D20).
  - Bauteile und einzelne Dateien löschen; beides wandert in `_papierkorb` (D19).
  - Hochladen startet gleich nach der Dateiauswahl, mit Fortschrittsbalken und Meldung;
    mehrere Dateien auf einmal.
  - „Ordner auswählen …“ beim Lager-Ordner öffnet das Auswahlfenster des Explorers (D21).
  - Etiketten: lange Bezeichnungen brechen auf bis zu drei Zeilen um; passt eine trotzdem
    nicht, weist die Seite darauf hin.
- **0.7.0, Rückmeldung von Lukas zu 0.6.0 (2026-11-26):**
  - Bauteilseite: drei eigene Knöpfe „Bearbeiten“, „Umbenennen“, „Löschen“ mit Symbolen
    (D24). Umbenennen und Löschen haben eigene Seiten; Löschen fragt auf einer eigenen Seite
    nach und nennt den Ort des Papierkorbs. Die Seite „Bearbeiten“ ändert nur noch Angaben
    und Ort.
  - Papierkorb-Seite `/papierkorb` mit vollem Pfad, Wiederherstellen und „Im Explorer
    öffnen“; Link im Fußbereich der Startseite; die Meldung nach dem Löschen verlinkt darauf (D22). CLI:
    `lager trash list/restore/open`, API: `/api/v1/trash`. Anlass: Lukas hat den Ordner
    `_papierkorb` nicht gefunden; er lag im Lager-Ordner, nicht im Projektordner.
  - Fehler behoben: Zwei Löschungen in derselben Sekunde landeten im selben Zeit-Ordner.
  - `config.yaml` ist lokal (`.gitignore`), eingecheckt ist die Vorlage `config.example.yaml`
    (D23). Lukas: Die bisherige Konfiguration war nur zum Testen.
- **0.8.0, Automatisch ergänzen, Schritt 1: Grundgerüst „Vorschlag“** (KONZEPT.md §6d, D26):
  - Kasten „Automatisch ergänzen“ oben auf `/neu`: Eingabe → Vorschlag unter
    `_entwuerfe/<Zeitpunkt>/draft.yaml` → Seite „Vorschlag prüfen“ (`/vorschlag/<ID>`) mit
    Herkunft unter jedem vorgeschlagenen Wert → „Bauteil anlegen“ oder „Vorschlag verwerfen“
    (Papierkorb, zurückholbar). Offene Vorschläge stehen auf `/neu`.
  - Noch ohne Suche: Vorgeschlagen wird nur die Bezeichnung aus der Eingabe; die Seiten sagen
    das. Gefundene Dateien im Vorschlags-Ordner werden beim Anlegen schon einsortiert.
  - Kern `drafts.py`; CLI `lager draft new/list/show/save/discard`; API `/api/v1/drafts`
    (ohne Speichern, D26). Formularfelder von `/neu` liegen jetzt in `_part_fields.html`,
    die Auswertung in `part_form` und `_create_from_form` (für `/neu` und den Vorschlag).
  - Papierkorb kennt die Art „Vorschlag“; Zeitpunkt-Ordner legt `trash.claim_stamp_folder` an
    (Papierkorb und Vorschläge).
  - **Nach Lukas' Rückmeldung (2026-11-27) im Hintergrund (D27):** „Vorschlag erstellen“
    kehrt sofort zu `/neu` zurück (leeres Feld mit Fokus); `server/worker.py` bereitet die
    Vorschläge einen nach dem anderen vor; die Liste zeigt den Stand und lädt nach; die Zahl
    fertiger Vorschläge steht am Plus.
  - **Landeseite (D29, Wunsch von Lukas):** Nach dem Anlegen (von Hand oder aus einem
    Vorschlag) und nach dem Wiederherstellen eines ganzen Bauteils geht es auf die
    Startseite: „„X“ ist angelegt.“ bzw. „… ist aus dem Papierkorb zurück.“ mit Link „Zum
    Bauteil“ (`/?hinweis=angelegt|wiederhergestellt&teil=X`, nur gemeldet, wenn es das
    Bauteil gibt). Eine wiederhergestellte Datei führt weiter auf die Seite ihres Bauteils.
  - **Kaputte Knöpfe bei Lukas (0.7.0) behoben (D28):** Ursache war die alte `style.css` im
    Zwischenspeicher seines Browsers (nachgestellt: ohne die neuen Regeln werden die Symbole
    riesig und schwarz). Jetzt `Cache-Control: no-cache` und `?v=<Kennung>` für `style.css`
    und `app.js`; die Symbole tragen Größe und Strich auch am SVG.
- **0.9.0, Automatisch ergänzen, Schritt 3: Hinweise der KI** (KONZEPT.md §6d, D30):
  - `llm.py`: Anbindung an LM Studio nur mit der Standardbibliothek; Einstellungen aus
    `config.yaml` (`llm.base_url`, `llm.model`, `llm.reasoning_effort` Standard `low`,
    `llm.timeout`); verständliche Fehlertexte („nicht erreichbar … Läuft der Server?“).
  - `assist.py`: Stufe in `drafts.STAGES`; Prompt und Schema aus dem Probelauf; schreibt den
    Abschnitt `ai` (Suchbegriffe, Einordnung, Chips, Hersteller, Gehäuse, Beschreibung,
    Selbsteinschätzung). Füllt keine Felder.
  - Seite „Vorschlag prüfen“: Kasten „Hinweise der KI“ mit Knöpfen zum Übernehmen in
    Bezeichnung, Beschreibung, Hersteller; „Erneut vorbereiten“. CLI `lager draft prepare`.
  - Fehlschlag der KI → Stand „Fehler beim Vorbereiten“ mit Grund; ohne Einrichtung nur ein
    Hinweis. `tools/demo_server.py --ki` nutzt die KI aus der eigenen `config.yaml`.
  - Mouser zurückgestellt (Lukas, 2026-11-27); Alternativen recherchiert (KONZEPT.md §6d).
  - **Modellauswahl für alle (D31, Wunsch von Lukas):** Seite `/einstellungen/ki` „KI und
    Websuche“ (Link im Fußbereich der Startseite), `lager ai models | use | status`. `lmstudio.py` lädt das
    gewählte Modell selbst über `lms` mit einem Anteil nach dem freien Grafikspeicher und
    entlädt beim Wechsel das alte. Standard Muse Glimmer.
  - **Recherche im Netz über SearXNG (D32, Wunsch von Lukas), erste Fassung:** `websearch.py`
    (Suche, Seiten lesen ohne Abrufe ins eigene Netz), `research.py` (KI wählt Datenblatt und
    Quellen aus der Trefferliste, PDF in den Vorschlag, Hersteller und Beschreibung mit
    Belegprüfung). Abschnitt „Recherche im Netz“ auf der Prüfseite, Datenblatt dort ansehen
    (`/vorschlag/<ID>/datei/<Datei>`). SearXNG-Adresse auf derselben Seite oder mit
    `lager ai searxng`.
  - **Fortschritt und Abbrechen:** Jede Stufe meldet Schritte (`log` in `draft.yaml`), die
    wartende Seite zeigt sie; „Vorbereiten abbrechen“ bzw. `lager draft cancel`.
- **0.9.1 (2026-11-29, Freigabe von Lukas):** PDF-Leser `pypdf` (neue Abhängigkeit): die
  Recherche liest das geladene Datenblatt (erste 6 Seiten) zuerst, mit Belegprüfung.
  SearXNG mit Docker vorbereitet (`tools/searxng/`, `tools/searxng.py`, §4a); seit 2026-11-29
  in Betrieb. Grenzen der Recherche in KONZEPT.md §6d.
- **0.9.2 (2026-11-29, Festlegung von Lukas, D34):** Letzte Stufe `assist.fill_stage`: Die KI
  füllt Bezeichnung, Kategorie, Unterkategorie, Beschreibung, Hersteller und Aliase vor
  (Herkunft `kind: ai`, „Vorschlag der KI“ in Warnfarbe; Belegtes hat Vorrang) und schreibt
  frei formulierte Notizen mit Vermerk „KI-Zusammenfassung, ohne Gewähr“: die einzige
  Ausnahme von „Nichts erfinden“ (auch in CLAUDE.md Regel 5). `tools/demo_server.py --ki`
  übernimmt auch die SearXNG-Adresse.
- **0.10.0 (2026-12-23, Auftrag von Lukas, D35): Mouser-Stufe.** Geändert: `mouser.py` (neu),
  `drafts.py`, `research.py`, `assist.py`, `websearch.py`, `cli.py`, `server/app.py`,
  `server/schemas.py`, Vorlagen `draft.html`, `new.html`, `ai_settings.html`, `style.css`,
  `tests/test_mouser.py` (neu), `tests/test_research.py`, `tests/conftest.py`,
  `tools/demo_server.py`, `config.example.yaml`, Doku.
  - `mouser.py`: Stufe zwischen `assist.stage` und `research.stage`. Genaue Suche mit der
    Eingabe (und ihren Wörtern, die wie eine Bestellnummer aussehen): genau ein Teil →
    übernommen (Bezeichnung, Hersteller, Beschreibung „von Mouser“, Datenblatt als PDF).
    Sonst Auswahlliste aus genauen Treffern zu den Suchbegriffen der KI und gefilterten
    Treffern der Stichwortsuche. Module und Standardbauteile nur genau.
  - Übernehmen eines Treffers: Seite (`POST /vorschlag/<ID>/mouser`), `lager draft pick`,
    `POST /api/v1/drafts/<ID>/mouser`; Kern `drafts.choose_candidate` → `mouser.choose`.
  - Die Recherche füllt nur noch Lücken (`research.NOT_NEEDED`, wenn Mouser alles hat); die
    KI überschreibt Mouser nicht und sieht beim Vorausfüllen die Werte und die Kategorie
    von Mouser.
  - Seite „KI und Websuche“ und `lager ai status` zeigen, ob ein Schlüssel eingetragen ist.
  - `websearch.pdf_to_text`: Text aus bloßen Zeichennamen („/G72/G69 …“) zählt als leer;
    `pypdf`-Warnungen sind abgeschaltet.
  - `tools/demo_server.py --mouser` (nur Mouser, ohne KI); `--ki` nimmt Mouser mit.
- **0.11.0 (2026-12-23, Auftrag und Wünsche von Lukas, D36, D37).** Geändert: `photo.py`
  (neu), `llm.py`, `drafts.py`, `assist.py`, `mouser.py`, `names.py`, `search.py`, `cli.py`,
  `server/app.py`, `server/schemas.py`, Vorlagen `new.html`, `draft.html`, `_drafts.html`,
  `_part_fields.html`, `_existing.html` (neu), `_source.html`, `_icons.html`, `edit.html`,
  `part.html`, `style.css`, `app.js`, `tests/test_photo.py` und `tests/test_duplicates.py`
  (neu), `tests/test_drafts.py`, `tests/test_server_write.py`, Doku.
  - **Foto als Eingabe (D36):** Knopf „Foto“ auf `/neu` neben „Vorschlag erstellen“
    (Kamera-App des Handys über ein Dateifeld, ohne HTTPS). `app.js` sammelt bis zu vier
    Fotos in einer Ablage und verkleinert sie auf 1600 Pixel; abgeschickt wird mit dem
    Knopf „Vorschlag erstellen“ dort (bis 0.11.0: von selbst nach fünf Sekunden).
    `drafts.create_from_photos` legt den Vorschlag an (Fotos unter
    `images/`), `photo.stage` läuft als erste Stufe: Die KI liest die Beschriftung und
    bildet die Eingabe (Herkunft `photo`). `llm.chat_json` nimmt dafür Bilder an.
  - **Neu suchen:** `drafts.retry_with` (Seite „Erneut vorbereiten“ mit geändertem
    Suchbegriff, `lager draft retry`, `POST /api/v1/drafts/<ID>/retry`): neuer Vorschlag mit
    berichtigtem Suchbegriff, Fotos als Kopie dabei, der alte in den Papierkorb.
  - **„Gibt es schon im Lager“ (D37):** `search.find_existing` und `existing_for`; Hinweis
    unter der Bezeichnung (`_existing.html`, beim Tippen über `/neu/vorhanden`), in der
    Liste der Vorschläge, nach „Vorschlag erstellen“, in `lager draft show`,
    `GET /api/v1/existing`. Bei gleicher Bezeichnung oder Alias legen Seite und CLI nur mit
    dem Häkchen bzw. `--trotzdem` an.
  - **Notizen:** Feld so hoch wie sein Inhalt (`_notes_rows`, 6 bis 30 Zeilen); auf der
    Bauteilseite bleiben die Zeilenumbrüche erhalten.
- **0.12.0 (2026-12-23, Wünsche von Lukas, D38).** Geändert: `search.py`, `cli.py`,
  `server/app.py`, `server/schemas.py`, Vorlagen `locations.html` (neu), `_results.html`,
  `base.html`, `part.html`, `new.html`, `style.css`, `app.js`, `tests/test_locations.py`
  (neu), `tests/test_photo.py`, `tests/test_cli.py`, `README.md`, Doku.
  - **Suche nach Lagerfach:** `search.search(…, location=)`, `location_matches` (ein Fach
    und alles darunter), `list_locations`. Seite `/faecher`, Startseite mit `?fach=`,
    Link vom Lagerfach der Bauteilseite, `lager part search -l`, `lager location list`,
    `GET /api/v1/parts?location=`, `GET /api/v1/locations`.
  - **Foto-Ablage:** keine Wartezeit mehr; „Vorschlag erstellen“, „+ Foto“ und „✕“ in einer
    Zeile, Vorschaubilder 64 px, das Textformular weicht der Ablage (`.has-photos`),
    kürzere Hinweistexte auf `/neu`.
- **0.13.0 (2026-12-25, Wünsche von Lukas nach der ersten Nutzung, D39).** Geändert:
  `drafts.py`, `mouser.py`, `cli.py`, `server/app.py`, `server/schemas.py`, Vorlagen
  `new.html`, `draft.html`, `_drafts.html`, `style.css`, `app.js`, `tests/test_drafts.py`,
  `tests/test_mouser.py`, `tests/test_photo.py`, Doku.
  - **Lagerfach gleich mitgeben:** `drafts.create(root, text, location)` und
    `create_from_photos(root, photos, location)`; `location` in `draft.yaml`,
    `Draft.location`. Feld „Lagerfach (optional)“ im Textformular und in der Foto-Ablage;
    `_draft_form` belegt das Feld auf der Prüfseite vor; `lager draft new -l`,
    `lager draft save` nimmt es als Vorgabe.
  - **Erneut vorbereiten ohne Mouser:** `drafts.restart(root, id, skip)` legt einen neuen
    Vorschlag mit `skip: [mouser]` an (Fotos und Lagerfach kommen mit, ein aus Fotos
    gelesener Suchbegriff wird neu gelesen, der alte in den Papierkorb); `mouser.stage`
    fragt dann nicht an (`mouser.SKIPPED`). Knöpfe über das Makro `erneut` in `draft.html`
    („Erneut vorbereiten“ + „ohne Mouser“, danach „Erneut mit Mouser“ + „ohne Mouser“);
    Route `POST /vorschlag/<ID>/erneut` mit Feld `mouser` = ohne/mit; `lager draft retry
    <ID> --ohne-mouser`; `POST /api/v1/drafts/<ID>/restart`. `retry_with` nimmt `skip`
    ebenfalls (CLI, API und seit 0.17.0 die Seite, wenn der Suchbegriff geändert wurde).
- **0.14.0 (2026-12-25, Auftrag von Lukas, D40): Bauteilbild.** Geändert: `images.py` (neu),
  `search.py`, `websearch.py`, `mouser.py`, `drafts.py`, `photo.py`, `cli.py`,
  `server/app.py`, `server/schemas.py`, Vorlagen `part.html`, `_results.html`, `draft.html`,
  `style.css`, `app.js`, `tests/test_images.py` (neu), `tests/test_mouser.py`, `README.md`,
  Doku.
  - **Regel:** `images.main_image(paths)`: `images/bild.*`, sonst das erste Bild in
    `images/`, sonst das erste Bild im Ordner. `search._part_dict` liefert es als `image`
    (aus den Dateien im Index berechnet, kein neues Feld im Schema).
  - **Anzeige:** `.card-thumb` in `_results.html`, `.part-image` in `part.html`, Vorschau
    in `draft.html` („wird das Bauteilbild“, `Draft.image`).
  - **Festlegen:** `images.set_main_image` (umbenennen nach `images/bild.<Endung>`, das
    bisherige wird `foto-<n>`); `POST /p/<teil>/bild`, `lager part image`,
    `PUT /api/v1/parts/<teil>/image`.
  - **Mouser:** `image_url` je Treffer (`ImagePath`), `mouser._load_image` beim Übernehmen,
    `websearch.fetch_image` (prüft den Inhalt, höchstens 5 MB, nur öffentliche Adressen).
  - **Foto aufnehmen** auf der Bauteilseite: zweites Formular mit `data-auto-upload` und
    `data-shrink`; `lagerShrink` in `app.js` ist jetzt eine gemeinsame Funktion.
- **0.15.0 (2026-12-25, Auftrag von Lukas, D41): Gemini als wählbare KI.** Geändert:
  `gemini.py` (neu), `llm.py`, `assist.py`, `photo.py`, `cli.py`, `server/app.py`, Vorlage
  `ai_settings.html`, `style.css`, `tests/test_gemini.py` (neu), `tests/conftest.py`,
  `tools/demo_server.py`, `config.example.yaml`, Doku. Kein neues Paket.
  - `llm.provider` wählt die KI. `LlmSettings.from_config` liefert bei `gemini`
    Einstellungen mit `remote` (GeminiSettings) und `fallback` (die lokale KI);
    `llm.chat_json` fragt dann Gemini und bei `gemini.LimitReached` die lokale KI
    (`_via_gemini`); `llm.prepare` lädt das lokale Modell nur, wenn es gebraucht wird.
  - `gemini.py`: `chat_json` (generateContent mit `responseJsonSchema`), Deutung von 429
    und 503 (`_limit`, `LimitReached`), Pause und Zähler im Arbeitsspeicher (`pause`,
    `paused`, `resume`, `next_reset`), `overview` für Seite und CLI; `_post` ist die
    einzige Stelle ins Netz.
  - Seite „KI und Websuche“: „Welche KI“, Abschnitt „Gemini (Google)“ mit Stand, Pause,
    „Pause aufheben“ und Modellwahl.
  - `tools/demo_server.py --gemini-ansicht`: die Seite mit Platzhalter-Schlüssel ansehen.
  - Vorher am selben Tag gebaut und auf Lukas' Wunsch entfernt: Claude (Anthropic) mit
    Kostenwächter. Davon steht nichts im Repository.
- **0.18.0 (2026-12-25, Wünsche von Lukas, D44 und D45): Symbol-Knöpfe, Desktop-Layout.**
  Geändert: `server/app.py`, Vorlagen `base.html`, `draft.html`, `_icons.html`, `_footer.html`,
  `start.html` (neu), `settings.html` (neu), `_root_form.html` (neu), `style.css`,
  `tests/test_server.py`, `test_drafts.py`, `test_mouser.py`, `test_photo.py`, `test_revise.py`,
  `test_labels.py`, `README.md`, Doku.
  - Knopfzeile: Klassen `.act`, `.act-discard` (rot), `.act-retry` (gelb), `.act-save` (grün,
    `margin-left: auto`); Symbole `check`, `retry`, `cart`, `cart_off` in `_icons.html`. Die
    Knöpfe haben keinen Text mehr: Tests suchen `aria-label`.
  - Menü: `<nav class="side">` in `base.html`, sichtbar ab 960 px (`style.css`, am Ende).
    Der aktive Eintrag ergibt sich aus `request.url.path` (`/start` → Startseite,
    `/einstellungen…` und `/anmelden` → Einstellungen, alles andere → Lager). Kopfzeile,
    `main` und Fußteil stecken in `<div class="page">`.
  - Neue Routen `GET /start` (`start.html`, Zahl der Fächer aus `search.list_locations`)
    und `GET /einstellungen` (`settings.html`). `_root_form.html` ist das Formular für den
    Lager-Ordner, eingebunden vom Fußteil und von den Einstellungen.
  - Stolperstein: Jede Seite enthält jetzt drei `<svg class="icon">` vom Menü. Wer in
    Tests `<svg` zählt (QR-Codes), zieht sie ab (`_count_codes` in `test_labels.py`).
- **0.17.0 (2026-12-25, Wunsch von Lukas, D43): Prüfseite entschlackt.** Geändert:
  `server/app.py`, Vorlagen `draft.html`, `retry.html` (neu), `style.css`, `photo.py` und
  `drafts.py` (nur Hinweistexte), `tests/test_drafts.py`, `test_mouser.py`, `test_photo.py`, Doku.
  - Erklärkasten und das aufklappbare „Falscher Suchbegriff?“ sind entfernt; die Route
    `POST /vorschlag/<ID>/eingabe` gibt es nicht mehr.
  - Makro `erneut` in `draft.html`: Die Knöpfe sind jetzt GET-Formulare auf
    `/vorschlag/<ID>/erneut[?mouser=ohne|mit]` (`_retry_page`, Vorlage `retry.html`).
  - Knopfzeile `.draft-actions` am Ende der Prüfseite: speichern, verwerfen, erneut
    vorbereiten, ohne Mouser. Der Speichern-Knopf steht außerhalb des Formulars und gehört
    über `form="werte"` dazu (Enter in einem Feld speichert weiter).
  - Fußteil: aus `base.html` nach `_footer.html` gezogen; nur `index.html` bindet ihn ein
    (`{% block footer %}`). Test `test_fussteil_nur_auf_der_startseite` in `test_server.py`.
  - `POST /vorschlag/<ID>/erneut` nimmt zusätzlich `eingabe`: geändert → `retry_with` (mit
    `skip` je nach Knopf), sonst wie bisher `restart` oder `requeue`. Ohne `eingabe` (alte
    Aufrufe) ändert sich nichts.
- **0.16.0 (2026-12-25, Wunsch von Lukas, D42): vorhandenes Bauteil neu ergänzen.** Geändert:
  `drafts.py`, `cli.py`, `server/app.py`, `server/schemas.py`, Vorlagen `redo.html` (neu),
  `part.html`, `draft.html`, `_drafts.html`, `_icons.html`, `style.css`, `tests/test_revise.py`
  (neu), `tests/test_manage.py`, `README.md`, Doku.
  - Kern: `drafts.create_for_part` (Vorschlag mit `target`), `drafts.revise` (übernimmt in
    das vorhandene Bauteil; nichts wird überschrieben oder gelöscht).
  - Seite: Knopf „Neu ergänzen“ (`/p/<teil>/neu-ergaenzen`, Vorlage `redo.html`); Prüfseite
    mit „bisher“-Kasten und „Bauteil aktualisieren“; `_keep_from_part` belegt das Formular
    (neue Werte vor, Fach, Menge und Ort vom Bauteil, Aliase und Tags zusammengeführt,
    eigene Notizen bleiben); `_revise_from_form` speichert.
  - CLI `lager draft new --teil`, `lager draft save` erkennt die Überarbeitung; API
    `POST /api/v1/drafts` mit `part`.

## 3. Arbeitsregeln

Sie stehen vollständig in `CLAUDE.md`. Die wichtigsten:

- **Vor jedem Commit fragen**; nach dem Ja committen und direkt auf `main` pushen.
- **Deutsch** für alles Sichtbare, englische Namen im Code.
- **Doku mitziehen** (`KONZEPT.md`, `HANDOVER.md`, bei neuen Befehlen auch `README.md`).
- **Tests müssen bestehen**, bevor etwas als fertig gilt. Sichtbares zusätzlich im Browser prüfen.
- **Nichts erfinden** (Bestände, Kennwerte, Datenblätter).
- **Nichts Privates ins öffentliche Repository:** keinen Rechnernamen, keine IP, keinen
  privaten Pfad in Code, Doku, Tests oder Commit-Nachrichten. Die `config.yaml` steht nicht in
  Git (D23).

## 4. Einrichten und Befehle

Python 3.14 ist für das Benutzerkonto installiert. Das venv liegt in `.venv` (nicht in Git).

```bat
.venv\Scripts\python.exe -m pip install -r requirements.txt -e .
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\lager.exe status
.venv\Scripts\lager.exe serve
```

| Befehl | Zweck |
|---|---|
| `lager status`, `lager init <pfad>`, `lager root set/unset/detect` | Lager-Ordner anzeigen, anlegen, einstellen |
| `lager category add/list/remove` | Kategorien; `list` zeigt auch die Unterkategorien |
| `lager part new "<TEIL>" -c <kategorie> [-s <Unterkategorie>] …` | Bauteil anlegen |
| `lager part edit <TEIL> --location … --quantity …` | Angaben ändern |
| `lager part rename <ALT> "<NEU>"` | umbenennen; die alte Bezeichnung wird Alias |
| `lager part move <TEIL> [-c <kategorie>] [-s <Unterkategorie>]` | verschieben; `-s ""` = direkt in die Kategorie |
| `lager part remove <TEIL>` | Bauteil in den Papierkorb |
| `lager part show <TEIL>` | `part.yaml` und Dateien aus dem Ordner zeigen |
| `lager part search [begriff] [-c kategorie] [-l fach]` | im Index suchen; `-l A-03` zeigt, was in Fach A-03 und darunter liegt, `-l -` die Bauteile ohne Fach |
| `lager location list [begriff]` | alle Lagerfächer mit Zahl und ersten Namen ihrer Bauteile |
| `lager part attach <TEIL> <datei>… [--move]` | Dateien aufnehmen (das erste Bild wird das Bauteilbild) |
| `lager part image <TEIL> [<Bild im Ordner>]` | Bauteilbild und Bilder zeigen oder ein Bild als Bauteilbild festlegen (es heißt danach `images/bild.<Endung>`) |
| `lager part detach <TEIL> <datei>…` | Dateien in den Papierkorb |
| `lager part open <TEIL> [--file PFAD \| --folder]` | Datenblatt, Datei oder Ordner öffnen |
| `lager index rebuild`, `lager index status` | Index neu aufbauen, Zustand zeigen |
| `lager qr url [ADRESSE]` | Adresse der QR-Codes zeigen (mit Vorschlag) oder speichern |
| `lager qr make <TEIL>… [--format svg\|png] [--out ORDNER] [--url BASIS]` | einzelne QR-Bilder schreiben |
| `lager trash list`, `lager trash restore <ID>`, `lager trash open` | Papierkorb ansehen, Eintrag zurückholen, Ordner im Explorer öffnen |
| `lager draft new "<Eingabe>"`, `lager draft list`, `lager draft show <ID>` | Vorschlag anlegen und gleich vorbereiten (die CLI wartet; die Seite arbeitet im Hintergrund), Liste mit Stand, ansehen (jeder Wert mit Herkunft) |
| `lager draft save <ID> [-c <kategorie>] [-p <Bezeichnung>] …`, `lager draft discard <ID>` | Vorschlag als Bauteil speichern (fehlende Angaben aus dem Vorschlag) oder in den Papierkorb |
| `lager draft prepare <ID>` | Vorschlag noch einmal vorbereiten, z. B. nachdem LM Studio gestartet wurde |
| `lager draft cancel <ID>` | Vorbereiten abbrechen; danach von Hand ergänzen |
| `lager draft new --foto <Datei> [--foto <Datei>]` | Vorschlag aus bis zu vier Fotos (Bauteil, Verpackung, Etikett der Tüte): Die KI liest daraus den Suchbegriff |
| `lager draft new --teil <Bezeichnung> ["<Suchbegriff>"]` | Vorschlag für ein vorhandenes Bauteil („Neu ergänzen“); `lager draft save <ID>` aktualisiert es dann: Angegebenes und Vorgeschlagenes ersetzt, alles andere bleibt |
| `lager draft retry <ID> ["<Suchbegriff>"] [--ohne-mouser]` | von vorn anfangen: neuer Vorschlag (Fotos und Lagerfach kommen mit), der alte in den Papierkorb. Ohne Suchbegriff werden Fotos neu gelesen; `--ohne-mouser` lässt Mouser aus (Recherche und KI füllen alles) |
| `lager draft new "<Eingabe>" -l <Fach>` (auch mit `--foto`) | das Lagerfach gleich mitgeben; `lager draft save` übernimmt es, wenn `--location` fehlt |
| `lager part new … [--trotzdem]`, `lager draft save … [--trotzdem]` | legen nichts an, wenn es das Bauteil unter einem Alias schon gibt; `--trotzdem` legt es doch an |
| `lager draft pick <ID> <Nummer>` | einen Treffer aus der Auswahlliste von Mouser in den Vorschlag übernehmen (Nummer aus `lager draft show`); speichert nichts |
| `lager ai models`, `lager ai use <Modell> [--denkstufe low\|standard]`, `lager ai status` | Modelle in LM Studio mit Anteil auf der Grafikkarte; Modell für alle wählen; Stand von KI, SearXNG und Mouser (nur ob ein Schlüssel eingetragen ist) |
| `lager ai searxng <Adresse>` | Adresse der eigenen SearXNG speichern und prüfen (`""` schaltet die Recherche ab) |
| `python tools/demo_server.py --ki` | Wegwerf-Lager mit KI, Websuche und Mouser aus der eigenen `config.yaml` (Abschnitte `llm`, `websearch`, `mouser`); in `.claude/launch.json` als `lager-demo-ki` auf Port 8766 |
| `lager ai provider <lmstudio\|gemini>` | wählt, welche KI Vorschläge vorbereitet |
| `lager ai gemini [--modell <Kennung>]` | zeigt Gemini (Schlüssel eingetragen?, Modell, lokale KI zum Ausweichen) oder ändert das Modell |
| `python tools/demo_server.py --gemini-ansicht` | Wegwerf-Lager mit Platzhalter-Schlüssel: die Seite „KI und Websuche“ mit Gemini ansehen (`lager-demo-gemini`, Port 8768); Google lehnt Anfragen damit ab |
| `python tools/demo_server.py --mouser` | Wegwerf-Lager nur mit Mouser (ohne KI, in Sekunden fertig): Trefferlisten ansehen; `lager-demo-mouser` auf Port 8767 |
| `python tools/probelauf.py mouser [Begriff …] [--exakt]` | Mouser-Schlüssel prüfen, Trefferlisten ansehen (Schlüssel aus `config.yaml`, wird nie ausgegeben) |
| `python tools/probelauf.py modell [--model ID] [--bild PFAD] [--json DATEI] [--denken niedrig]` | ein geladenes Modell über LM Studio auf Tempo und Güte testen |
| `python tools/probelauf.py reihe --ordner ORDNER [--bild PFAD] [--stunden N]` | alle Modelle in LM Studio nacheinander laden und testen, beide Denkstufen, Übersicht in `ORDNER/uebersicht.md`; schon getestete werden übersprungen, am Ende wird alles entladen |
| `lager serve [--host H] [--port P]` | Web-Server starten; fürs Handy `--host 0.0.0.0` |

Jeder Befehl kennt `--json`. Fehler: Exit-Code ungleich 0 und deutsche Meldung auf stderr.

## 4a. SearXNG einrichten (Websuche für die Recherche, Docker)

Einmalig, von Lukas selbst (braucht Admin-Rechte, einen Neustart und das Bestätigen der
Nutzungsbedingungen von Docker Desktop, für private Nutzung kostenlos):

1. PowerShell **als Administrator**: `wsl --install`, danach Windows neu starten.
2. Docker Desktop installieren: `winget install -e --id Docker.DockerDesktop` (oder von
   docker.com), starten, Bedingungen bestätigen; WSL-2 als Grundlage lassen.
3. Im Projektordner: `.venv\Scripts\python.exe tools\searxng.py start`. Legt beim ersten Mal
   `tools/searxng/.env` mit einem geheimen Schlüssel an (nicht in Git), lädt das Abbild
   `searxng/searxng`, startet den Container `lager-searxng` auf `127.0.0.1:8888`, prüft die
   Suche und trägt `websearch.searxng_url` in `config.yaml` ein.

Danach: `tools/searxng.py status` (läuft, sucht?), `tools/searxng.py stop`. Der Container
startet mit Docker Desktop von selbst wieder. Läuft der Lager-Server schon, ihn neu starten
oder die Adresse unter „KI und Websuche“ speichern.

## 5. Aufbau des Codes

```
src/lager/
  config.py         config.yaml laden; set_lager_root und set_public_url ändern nur ihre Zeile;
                    ensure_config_file legt eine fehlende config.yaml aus der Vorlage an
  root.py           Lager-Ordner erkennen und prüfen; create_structure legt ein leeres Lager an
  names.py          Regeln für Ordnernamen (Bezeichnungen, Unterkategorien): clean, check
  categories.py     categories.yaml; normalize_id; Unterkategorien: normalize_subcategory,
                    subcategory_dir (vorhandene Ordner ohne Rücksicht auf Groß/Klein), subcategories
  parts.py          create_part, update_part, move_part (umbenennen, verschieben), delete_part,
                    find_part_dir, location_of
  files.py          Dateien aufnehmen (nach Art einsortieren, nie überschreiben); remove_file
  trash.py          Papierkorb: move_to_trash verschiebt nach <root>/_papierkorb/<Zeit>/<Pfad>;
                    entries, find_entry, restore_problem, restore; local_time für die Anzeige;
                    claim_stamp_folder, is_stamp, stamp_iso (Zeitpunkt-Ordner, auch für Vorschläge)
  llm.py            LM Studio (OpenAI-kompatibel): LlmSettings.from_config, chat_json, LlmError;
                    _post ist die einzige Netzwerk-Stelle (in Tests gesperrt); clean_text/list
  assist.py         Hinweise der KI: SYSTEM, SCHEMA, classify, stage (für drafts.STAGES), clean
  lmstudio.py       LM Studio steuern über `lms`: models, loaded, gpu_memory, gpu_ratio, overview,
                    ensure_loaded (lädt mit passendem GPU-Anteil), unload; _run ist die einzige
                    Stelle, die Programme startet (in Tests gesperrt)
  websearch.py      SearXNG-Suche (search, check), Seiten lesen (fetch, html_to_text), keine Abrufe
                    ins eigene Netz (check_public_url); _open ist die einzige Netz-Stelle
  research.py       Recherche-Stufe: queries_for, Auswahl durch die KI, Datenblatt laden,
                    Lesen mit Belegprüfung (verify), clean; füllt nur Lücken (NOT_NEEDED)
  gemini.py         Gemini (Google) als KI: GeminiSettings, chat_json (generateContent),
                    LimitReached, Pause und Zähler (pause, paused, resume, next_reset),
                    overview, save_model; _post ist die einzige Stelle, die zu Google geht
                    (in Tests gesperrt)
  images.py         Bauteilbild: main_image (Regel nach Dateinamen), set_main_image
                    (umbenennen), pictures_in, detect (Bildformat nach Inhalt)
  photo.py          Fotos als Eingabe: detect, check (Bildformat nach Inhalt), read, stage
                    (erste Stufe: KI liest die Beschriftung und bildet die Eingabe), clean
  mouser.py         Mouser-Stufe: api_key, search_exact, search_keyword, own_terms, _relevant
                    (Filter der Stichwortsuche), stage, apply, choose, selected, clean;
                    _post ist die einzige Stelle, die zu Mouser geht (in Tests gesperrt)
  drafts.py         Vorschläge („Automatisch ergänzen“): create (Stand queued), process (Stufen aus
                    STAGES, Sperrdatei .in-arbeit), pending, process_pending, load, entries,
                    create_from_photos (Vorschlag aus Fotos), retry_with (anderer Suchbegriff),
                    choose_candidate (Treffer von Mouser übernehmen),
                    finish (Dateien ins neue Bauteil, Vorschlag weg), save (für die CLI),
                    discard (Papierkorb), describe_source (Herkunft als Text und sicherer Link)
  labels.py         QR-Etiketten: Adresse (Vorschlag, Prüfung), QR-Code, Text einpassen, A4-Seiten
  dialogs.py        pick_folder: Ordner-Auswahlfenster als eigener Prozess; reveal: Ordner im Explorer
  folder_dialog.py  das Auswahlfenster selbst (python -m lager.folder_dialog, tkinter)
  schema.sql        Schema des Index, reines SQL
  db.py             Index öffnen, Schema anlegen, Version prüfen
  indexer.py        Ordner einlesen (scan), Index aufbauen (rebuild), status, ensure_index
  search.py         search (auch nach Lagerfach), get_part, find_by_alias, list_categories,
                    find_file, list_locations, location_matches, find_existing, existing_for
                    („gibt es schon“) — einfache dicts
  cli.py            alle Befehle (Typer); main() stellt die Ausgabe auf UTF-8
  server/
    app.py          FastAPI: REST-API (/api/v1), /files, Seiten; create_app(root, cfg, config_path, bind_host);
                    startet und stoppt den Arbeiter (lifespan); style.css/app.js mit no-cache und ?v=
    worker.py       DraftWorker: Thread, der wartende Vorschläge vorbereitet (wake, run_once)
    schemas.py      Antwort- und Eingabe-Formate der API
    templates/      base, index, _results (Trefferliste), part, new, edit, rename, delete, trash,
                    draft („Vorschlag prüfen“), _drafts (Liste mit Stand, auch zum Nachladen),
                    _part_fields (Felder von new und draft), _source (Herkunft eines Werts),
                    ai_settings („KI und Websuche“), _subcategory, _icons (Symbole als SVG),
                    labels, login
    static/         style.css, app.js (Suche beim Tippen, Unterkategorien, Hochladen mit
                    Fortschritt, Rückfrage vor dem Löschen, Ordner-Auswahl, Vorschläge nachladen)
tests/
  conftest.py            Test-Lager (lager_voll), Test-Browser (client, phone, geschuetzt), Test-Netz (netz),
                         Sperre für echte Fenster (keine_fenster)
  test_core.py           Lager-Ordner, Kategorien, Bauteile, config
  test_index.py          Index und Suche
  test_files.py          Dateien aufnehmen, eindeutige Bezeichnung, Pfad in config.yaml
  test_cli.py            CLI: UTF-8, Index, Suche, attach, open
  test_server.py         Server lesend
  test_server_write.py   Server schreibend: anlegen, hochladen, Lager-Ordner, Rückmeldung
  test_phase2.py         bearbeiten (Kern, CLI, Web, API), Suche beim Tippen, Anmelden
  test_labels.py         QR-Etiketten: Adresse, Größen, QR-Code, Text, Seiten, Seite /etiketten, CLI
  test_manage.py         freie Bezeichnungen, Unterkategorien, umbenennen, verschieben, löschen,
                         Knöpfe der Bauteilseite, Meldungen beim Hochladen, Ordner-Auswahl
  test_trash.py          Papierkorb: Inhalt, Wiederherstellen, Seiten, API, CLI
  test_drafts.py         Vorschläge: Kern, Vorbereiten und Arbeiter, Papierkorb, Seiten, API, CLI
  test_assist.py         KI: Einstellungen, Anfrage, Fehlertexte, Stufe, Seite, API, CLI (mit Attrappe)
  test_ki_einstellungen.py  Modellauswahl, GPU-Anteil, Laden über lms, config-Zeilen, Seite, lager ai
  test_research.py       SearXNG, Seiten lesen, Belegprüfung, Recherche-Stufe, Abbrechen, Seite
  test_mouser.py         Mouser: Suche, Fehlertexte ohne Schlüssel, Filter, Stufe, Zusammenspiel mit
                         KI und Recherche, Auswahlliste auf Seite, API und CLI (Attrappe `shop`)
  test_photo.py          Fotos als Eingabe: Bildformate, Stufe, neu suchen, Seiten, API, CLI
  test_duplicates.py     „Gibt es schon im Lager“: Kern, Seiten, API, CLI; Höhe des Notizen-Felds
  test_locations.py      Suche nach Lagerfach: Kern, Startseite, Seite „Lagerfächer“, API, CLI
  test_images.py         Bauteilbild: Regel, Festlegen, Trefferliste, Bauteilseite, API, CLI, Bild laden
  test_gemini.py         Gemini: Zugang, Anfrage, Grenzen und Pause, Wechsel auf die lokale KI, Seite, CLI
  test_revise.py         Neu ergänzen: Vorschlag für ein vorhandenes Bauteil, Übernehmen, Seiten, API, CLI
tools/
  demo_server.py         Wegwerf-Lager mit Server für Sichtprüfungen im Browser (§7a); --ki mit LM Studio,
                         Websuche und Mouser; --mouser nur mit Mouser
  probelauf.py           Probelauf für „Automatisch ergänzen“: Mouser und lokale Modelle (§9)
  searxng.py             SearXNG mit Docker starten, prüfen, eintragen, stoppen (§4a)
  searxng/               docker-compose.yml, config/settings.yml; .env (Schlüssel) bleibt lokal
lager/                   Beispiel-Lager (liegt im öffentlichen Repository)
config.example.yaml      Vorlage (in Git): lager_root, server.host/port/public_url, write_token, file_kinds
config.yaml              Einstellungen dieses Rechners (nicht in Git, wird aus der Vorlage angelegt)
```

## 6. Verträge

Ändern nur mit Eintrag in `KONZEPT.md` und hier.

- **Ordner:** `<root>/categories.yaml`, `<root>/<kategorie>/[<Unterkategorie>/…]<Bezeichnung>/part.yaml`.
  Ordner mit Präfix `_` oder `.` ignoriert der Scanner (`_vorlage`, `_papierkorb`, `_entwuerfe`,
  `.lager`).
  Dateien: PDFs direkt im Bauteil-Ordner, `3d/`, `kicad/`, `images/` für die anderen Arten.
- **Überarbeitung (D42):** `target` in `draft.yaml` ist die Bezeichnung des vorhandenen
  Bauteils, das der Vorschlag überarbeitet (fehlt bei neuen Bauteilen). Speichern geht dann
  über `drafts.revise` statt `parts.create_part`: `move_part` (umbenennen, verschieben),
  `update_part` (nur genannte Felder), Dateien dazu (gleicher Inhalt wird übersprungen,
  gleicher Name bekommt eine Nummer), neues Bild über `images.set_main_image`. `retry_with`
  und `restart` geben `target` weiter. Gibt es das Bauteil nicht mehr, lässt sich der
  Vorschlag nur verwerfen.
- **Welche KI (D41):** `llm.provider` in `config.yaml`: `lmstudio` (auch ohne Angabe) oder
  `gemini`. Abschnitt `gemini`: `api_key` (nur lokal), `model`. Gilt Gemini, bleibt der
  Abschnitt `llm` die lokale KI zum Ausweichen. `gemini.LimitReached` (429, 503) führt zur
  Pause und zum Wechsel; jeder andere Fehler ist ein `LlmError` ohne Wechsel. Hat die
  lokale KI für Gemini geantwortet, tragen die Angaben der Antwort einen `note`.
- **Bauteilbild (D40):** ergibt sich aus den Dateinamen, steht in keiner Datei:
  `images/bild.<jpg|jpeg|png|webp|gif>`, sonst das erste Bild in `images/` (natürlich
  sortiert), sonst das erste Bild im Ordner (`images.main_image`). Das Bauteil nennt es im
  Feld `image` (relativ zum Bauteil-Ordner, leer = keines). Festlegen benennt um und
  überschreibt nie: Das bisherige `bild.*` wird `foto-<n>.<Endung>`. Im Vorschlag liegt das
  Produktbild von Mouser als `images/bild.<Endung>` mit `source` {kind: api, name: Mouser,
  url}; Abschnitt `mouser.image` = {url, file}.
- **Bezeichnung (D17):** so, wie sie eingegeben wurde; gültiger Ordnername unter Windows und Linux
  (`names.check`); im ganzen Lager eindeutig ohne Rücksicht auf Groß/Klein (D11). Sie ist der
  Ordnername und die Adresse `/p/<Bezeichnung>` (in Adressen kodiert, Leerzeichen als `%20`).
- **Kategorie-ID:** `a-z 0-9 -`. **Unterkategorie (D18):** Ordner in der Kategorie, Name =
  Anzeigename, bis zu 3 Ebenen. Beides kommt aus dem Pfad und steht nie in der `part.yaml`.
- **`part.yaml` (v1):** `part`, `name`, `manufacturer`, `aliases[]`, `quantity`, `unit`, `location`,
  `tags[]`, `notes`. Unbekannte Einträge bleiben beim Bearbeiten erhalten.
- **Umbenennen (D20):** Die alte Bezeichnung kommt in `aliases`; `/p/<alt>` leitet auf die neue
  Seite weiter, wenn genau ein Bauteil diesen Alias trägt (`search.find_by_alias`).
- **Löschen (D19):** nie endgültig, immer nach `_papierkorb/<JJJJMMTTTHHMMSSZ>/<Pfad im Lager>`.
  Jedes Löschen bekommt einen eigenen Zeit-Ordner (in derselben Sekunde mit `-2`, `-3`, …),
  darin genau ein Eintrag: ein Bauteil-Ordner oder eine Datei.
- **Papierkorb lesen (D22):** Die ID eines Eintrags ist der Name seines Zeit-Ordners. Der Weg
  vom Zeit-Ordner zum Eintrag besteht aus Ordnern mit genau einem Inhalt; ein Ordner mit
  `part.yaml` ist ein Bauteil, eine Datei am Ende eine Datei. Leere oder von Hand vermischte
  Zeit-Ordner werden übersprungen. Wiederherstellen schreibt nie über etwas: Fehlt der Platz
  oder ist die Bezeichnung vergeben, gibt es einen Grund statt einer Änderung. Ein Ordner mit
  `draft.yaml` ist ein verworfener Vorschlag (Art `draft`) und kommt nach `_entwuerfe/` zurück.
- **Vorschlag (D26, D27):** `<root>/_entwuerfe/<Zeitpunkt>/draft.yaml` (Schema 1) mit `id`,
  `created`, `updated`, `status` (queued/running/ready/failed), `error`, `input`, `fields` (je
  Feld `value` und `source` mit `kind` input/api/library/web/ai/photo, dazu `name`, `url`,
  `quote`) und
  `files`; gefundene Dateien liegen daneben. Während der Bearbeitung liegt dort `.in-arbeit`
  (Sperre, nach 30 Minuten verfallen). draft.yaml wird in einem Schritt ersetzt, nie halb
  geschrieben. Format: KONZEPT.md §6d. Gespeichert wird nur, wenn der Vorschlag fertig ist,
  und nur auf der Seite oder mit `lager draft save`, nicht über die API.
- **Vorausgefüllt von der KI (D34):** `source: {kind: ai}` an Bezeichnung, Kategorie,
  Unterkategorie, Beschreibung, Hersteller, Aliase, Notizen; nur in leere Felder (oder statt
  der Bezeichnung aus der Eingabe). Notizen beginnen mit `assist.NOTES_HEADER`.
- **Hinweise der KI (D30):** Abschnitt `ai` in `draft.yaml` (`model`, `at`, `seconds`,
  `search_terms`, `kind` part/module/generic, `main_chips`, `manufacturer`, `package`,
  `description`, `confidence` high/medium/low, `note`). Nie ein Wert in `fields`; ins Feld
  kommt ein Hinweis nur über einen Knopf, den Lukas drückt.
- **Recherche (D32):** Abschnitt `research` in `draft.yaml` (`queries`, `hits`, `datasheet`
  {url, file}, `read` [{url, title, accepted}], `rejected` [{field, value, url, reason}],
  `note`) und `log` [{at, text}]. Ein Wert aus dem Netz kommt nur mit bestandener
  Belegprüfung in `fields`, mit `source` {kind: web, url, quote}, und nie über einen
  vorhandenen Wert. Gesperrte Abrufe: nicht http(s), Adressen im eigenen Netz.
- **Mouser (D35):** Abschnitt `mouser` in `draft.yaml` (`at`, `terms`, `match`
  exact/choice/chosen/none, `selected` = Mouser-Nummer, `candidates` [{number,
  mouser_number, manufacturer, description, category, url, datasheet_url, exact}], `total`,
  `datasheet` {url, file}, `note`). Von selbst übernommen wird nur ein Teil, dessen
  Bestellnummer genau der Eingabe entspricht; alles andere nur durch
  `drafts.choose_candidate`. Werte von Mouser tragen `source` {kind: api, name: Mouser, url}.
  Ein Fehler bei Mouser macht den Vorschlag nicht zu `failed`. Der Schlüssel erscheint in
  keiner Ausgabe (auch nicht in Fehlertexten, `as_dict` oder der Einstellungsseite).
- **Foto als Eingabe (D36):** Abschnitt `photo` in `draft.yaml` (`files`, `read`, `term`,
  `seen`, `confidence`, `model`, `at`, `seconds`, `note`); Fotos im Ordner des Vorschlags
  unter `images/foto-<n>.<jpg|png|webp>` (Format nach Inhalt, höchstens vier, je 15 MB), in
  `files` mit `source` {kind: input}. Ein Vorschlag aus Fotos hat zunächst `input: ''`; die
  Stufe `photo.stage` setzt `input` auf den gelesenen Suchbegriff, die Bezeichnung bekommt
  `source` {kind: photo}. Bleibt `input` leer, laufen die übrigen Stufen nicht.
  `Draft.title` (Eingabe, sonst „Foto“) ist der Name für Listen und Meldungen.
- **Schon vorhanden (D37):** `search.find_existing` liefert Bauteile mit `match`
  part/alias/similar und `matched`. Verglichen wird ohne Rücksicht auf Groß/Klein, Leer- und
  Trennzeichen (`search.name_key`). Seite und CLI legen bei part/alias nur mit „trotzdem“
  an; `POST /api/v1/parts` prüft nicht.
- **Reihenfolge der Stufen:** Foto → Eingabe → KI (Suchbegriffe) → Mouser → Recherche (nur
  Lücken) → KI (Vorausfüllen). Vorrang der Werte: Mouser und belegte Werte vor Vorschlägen
  der KI.
- **Stufen (drafts.STAGES):** Aufruf `stage(root, doc, cfg, step)`; `step(text)` schreibt den
  Fortschritt und bricht mit `Cancelled` ab, wenn `.abbrechen` im Ordner liegt;
  `step.folder` ist der Ordner des Vorschlags. Fehler mit `for_user = True` erscheinen so,
  wie sie sind, als Grund am Vorschlag.
- **KI-Einstellungen (D31):** `llm.model` (Standard Muse Glimmer), `llm.reasoning_effort`,
  `llm.manage`, `llm.gpu_reserve_gb`, `llm.lms_path`, `websearch.searxng_url`. Geschrieben
  wird nur die eine Zeile (`config.set_section_value`).
- **Statische Dateien (D28):** `style.css` und `app.js` werden mit `?v=<Kennung des Inhalts>`
  eingebunden und mit `Cache-Control: no-cache` ausgeliefert. Symbole tragen Größe und Strich
  auch am SVG (Rückfall, falls eine alte `style.css` im Browser liegt).
- **Konfiguration (D23):** `config.yaml` ist je Rechner und steht nicht in Git; Vorlage ist
  `config.example.yaml`.
- **Index:** Tabellen `meta`, `categories`, `parts`, `part_aliases`, `part_tags`, `files`. Ein
  Neuaufbau leert und füllt sie in einer Transaktion. `parts.id` ist nicht stabil; dauerhafte
  Verweise nutzen `parts.rel_path`. `meta.generator` nennt die Programmversion; passt sie nicht,
  baut `ensure_index` neu auf. Das Schema ist seit 0.2 unverändert (Version 1).
- **JSON (D10):** Datensätze mit englischen Feldnamen (`part`, `name`, `category`, `subcategory`,
  `path`, `files[path, kind, ext, size, mtime]`), Rahmenfelder deutsch (`suche`, `anzahl`,
  `treffer`, `teile`, `dateien`, `warnungen`, `geloescht`, `papierkorb`, seit 0.12.0 `fach`
  in der Suche und `faecher`, `ohne_fach` in der Liste der Lagerfächer).
- **Vorschlag, Zusätze (D39):** `location` in `draft.yaml` ist das von Lukas mitgegebene
  Lagerfach (Text, höchstens 80 Zeichen, kein Eintrag in `fields`, keine Herkunft). `skip`
  ist eine Liste ausgelassener Stufen; bekannt ist nur `mouser` (`drafts.SKIPPABLE`),
  anderes wird beim Lesen verworfen und von `retry_with` abgelehnt. `skip` fehlt in der
  Datei, wenn nichts ausgelassen wird. Beides wandert bei `retry_with` und `restart` in
  den neuen Vorschlag (`location` immer, `skip` wie neu gewählt).
- **Drei Wege zum zweiten Versuch:** `requeue` (dieselben Stufen am selben Vorschlag,
  vorhandene Werte bleiben), `retry_with` (neuer Vorschlag mit anderem Suchbegriff),
  `restart` (neuer Vorschlag von vorn: aus Fotos gelesener Suchbegriff wird neu gelesen,
  ein getippter oder berichtigter bleibt). Die beiden letzten schieben den alten in den
  Papierkorb, damit nichts endgültig gelöscht wird (D19).
- **Lagerfach (D38):** `fach` (Web), `--location` (CLI), `location` (API) beschränken auf
  ein Fach und alles darunter (`search.location_matches`: gleicher Name oder Name plus
  Trennzeichen; Groß/Klein egal). `-` (`search.NO_LOCATION`) heißt „ohne Lagerfach“.
- **Server-Routen:** lesend `/` (auch `?fach=`), `/faecher`, `/api/v1/locations`, `/suche`, `/p/<teil>`, `/p/<teil>/bearbeiten`,
  `/p/<teil>/umbenennen`, `/p/<teil>/loeschen` (Rückfrage), `/neu`, `/etiketten`, `/papierkorb`,
  `/anmelden`, `/files/<pfad>`, `/api/v1/{health,parts,parts/<teil>,categories,index,trash}`,
  `/docs`. Schreibend `POST /neu`, `POST /p/<teil>/bearbeiten`, `POST /p/<teil>/umbenennen`,
  `POST /p/<teil>/loeschen` (mit `sicher=1`), `POST /p/<teil>/dateien`,
  `POST /p/<teil>/dateien/loeschen`, `POST /papierkorb/wiederherstellen`, `POST /index/rebuild`,
  `POST /einstellungen/lager-ordner`, `POST /einstellungen/ordner-waehlen`,
  `POST /papierkorb/oeffnen`, `POST /etiketten/adresse`, `POST /anmelden`, `POST /abmelden`,
  `POST /vorschlag/<ID>/mouser`, `POST /api/v1/drafts/<ID>/mouser`, `POST /neu/foto`,
  `POST /vorschlag/<ID>/erneut`, `POST /api/v1/drafts/photo`,
  `POST /api/v1/drafts/<ID>/retry`; lesend dazu `/neu/vorhanden` (Hinweis zum Nachladen) und
  `/api/v1/existing`,
  `POST /api/v1/{parts,parts/<teil>/files,categories,index/rebuild,trash/<id>/restore}`,
  `PATCH /api/v1/parts/<teil>`, `DELETE /api/v1/parts/<teil>`,
  `DELETE /api/v1/parts/<teil>/files/<pfad>`.
- **Meldungen nach einer Aktion** stehen in der Adresse der Zielseite und werden nur gezeigt,
  wenn sie stimmen: `/?hinweis=eingelesen|ordner|geloescht&teil=…`,
  `/p/<teil>?hochgeladen=…&geloescht=…&frueher=…&wiederhergestellt=…`,
  `/etiketten?hinweis=adresse`, `/papierkorb?hinweis=explorer`. Nach dem Löschen steht unter
  der Meldung ein Link zum Papierkorb (`erfolg_link` im Seiten-Kontext).
- **QR-Code (D15, D16):** Inhalt `<server.public_url>/p/<Bezeichnung>`; ein Etikett je Bauteil.
- **Schutz (D13, D14):** `/files/…` liefert nur Dateien aus dem Index, SVG nur als Download. Ohne
  `write_token` ist Schreiben im WLAN offen. Mit Token: Kopffeld `X-Lager-Token` oder Anmeldung im
  Browser (Cookie `lager_token`). Lager-Ordner ändern, Ordner-Auswahlfenster, „Im Explorer
  öffnen“ und „Adresse merken“ gehen nur bei einem Aufruf vom Server-PC selbst (`is_local`).

## 7. Stolpersteine

- **Shell und Anführungszeichen:** Dateien mit dem Write-Werkzeug anlegen. `cat <<EOF` bricht bei
  Texten mit Apostroph oder Anführungszeichen ab; das gilt auch für Python-Schnipsel in der Shell.
- **Gesperrte `lager.exe`:** Läuft ein `lager serve`, scheitert `pip install -e .` am Starter. Der
  Import funktioniert danach trotzdem. Sauber: Server beenden, dann installieren.
- **Alter Stand im Browser:** Nach Code-Änderungen den Server neu starten. Geänderte CSS- oder
  JS-Dateien lädt der Browser erst nach einem harten Neuladen.
- **Leeres Dateifeld:** Browser schicken es als leeren Text; deshalb `FormFiles` in `app.py`.
- **SQLite und Threads:** Verbindung in der Route öffnen (`open_index`), nicht per `Depends`.
- **Echte `config.yaml`:** Server-Tests übergeben immer `config_path` aus der Fixture.
- **Der Ordner „laufendes System“ benutzt Code und `config.yaml` des Projektordners.** Lukas
  startet den Server aus einer Kopie des Projekts (eigener Ordner mit kopierter `.venv`).
  Deren `lager.exe` ruft aber das Python der ursprünglichen `.venv` auf, und dort ist das
  Paket „editierbar“ auf `src/` des Projektordners eingetragen. Gelesen wird deshalb die
  `config.yaml` im Projektordner (`config.CONFIG_PATH`), nicht die in der Kopie; Änderungen
  an der Kopie (Code oder Einstellungen) wirken nicht. So blieb am 2026-12-25 ein in der
  Kopie eingetragener Gemini-Schlüssel ohne Wirkung. Prüfen: `python -c "import
  lager.config as c; print(c.CONFIG_PATH)"` mit dem Python, das den Server startet. Eine
  unabhängige Kopie bräuchte eine eigene `.venv` (`python -m venv`, dann `pip install -r
  requirements.txt -e .` in der Kopie); ob Lukas das will, ist offen (§10).
- **Gemini-Modelle sind unterschiedlich erreichbar:** Am 2026-12-25 hingen Anfragen an
  `gemini-3.8-flash` ohne Fehlermeldung, bis die Zeit ablief. Eine ausbleibende Antwort
  gilt deshalb wie 503 als „überlastet“ (lokale KI übernimmt). Bei Problemen zuerst ein
  anderes Modell probieren; `GET /v1beta/models` mit dem Schlüssel listet die Kennungen.
- **Gemini-Schlüssel:** steht nur in Lukas' lokaler `config.yaml` (`gemini.api_key`) und
  geht im Kopf der Anfrage mit (`x-goog-api-key`), nie in der Adresse. Nie ausgeben. Die
  Pause von Gemini lebt im Arbeitsspeicher (`gemini._state`): Tests setzen sie über
  `conftest.py` zurück und stellen die Uhr mit der Fixture `clock`.
- **Googles Fehlerantwort bei erreichtem Limit ist nicht dokumentiert** (nur 429
  RESOURCE_EXHAUSTED). `gemini._limit` rät die Art aus dem Text (`PerDay`, `retryDelay`).
  Nach dem ersten echten Limit die Antwort ansehen und die Deutung nachschärfen.
- **Geheimnisse:** Der Mouser-Schlüssel steht nur in Lukas' lokaler `config.yaml`
  (`mouser.api_key`). Nie ausgeben, nie in Doku, Tests oder Commit-Nachrichten schreiben.
  Er steht in der Adresse jeder Anfrage an Mouser: Fehler von `urllib` deshalb nie mit der
  Adresse weiterreichen (`mouser._call` baut eigene Texte).
- **Foto-Knopf und `.jsonly`:** `.js .jsonly { display: revert }` überschreibt `inline-flex`
  von `.with-icon`; deshalb gibt es `.js .with-icon.jsonly`. Das Dateifeld für Fotos ist mit
  JavaScript unsichtbar, wird aber weiter benutzt (`input.click()`); nach jedem Foto leert
  `app.js` das Feld, damit dasselbe Feld das nächste Foto aufnimmt.
- **Fotos im Browser prüfen:** Das Werkzeug zum Hochladen setzt eine Datei auf das
  Dateifeld; das löst denselben Ablauf aus wie die Kamera. Den Knopf selbst nicht anklicken
  (er öffnet den Dateidialog des Betriebssystems).
- **Bilder im Test-Lager:** IRLZ44N hat schon `images/foto.JPG` (und damit ein Bauteilbild);
  für Tests ohne Bild IRF540N nehmen. Die Trefferliste des Test-Lagers hat deshalb in jeder
  Karte den Platz für ein Bild.
- **Produktbilder von Mouser** kommen als WebP, auch wenn die Adresse auf `.jpg` endet;
  deshalb richtet sich die Endung nach dem Inhalt (`images.detect`).
- **„Gibt es schon“ in Tests:** Das Test-Lager enthält IRLZ44N (Alias IRLZ44NTR), IRF540N
  und IRF9540N. Ein Test, der ein Bauteil unter einem dieser Namen oder Aliase anlegt,
  braucht `trotzdem` im Formular.
- **Mouser antwortet in der Sprache des Kontos:** Beschreibungen und Kategorien kommen bei
  Lukas auf Deutsch („Lineare Spannungsregler“). Die Stichwortsuche ist unscharf; ohne den
  Filter `mouser._relevant` stehen fremde Teile in der Liste. Vereinzelt bricht Mouser die
  Verbindung ab; `_call` versucht es dann ein zweites Mal.
- **Vorlagen werden beim Start geladen:** Nach einer Änderung an `templates/*.html` den
  (Demo-)Server neu starten, sonst zeigt der Browser den alten Stand.
- **Texte auf der Prüfseite und Tests:** `test_drafts.py` zählt, wie oft „von Mouser“ auf
  der Seite steht. Feste Texte der Seite deshalb anders formulieren.
- **LM Studio bei Lukas:** Der Server lauscht auf Port **1235** (nicht 1234). Muse Glimmer
  (18 GB) passt nicht ganz in die 16 GB der Grafikkarte: laden mit
  `lms load meta/muse-glimmer -c 8192 --gpu 0.65 --ttl 3600`; der Anteil hängt vom freien
  Grafikspeicher ab (0.65 bis 0.82 in den Tests), `probelauf.py reihe` rechnet ihn selbst aus.
  Belegen andere Programme schon Grafikspeicher (am 27.11.: 2,3 GB), ist zu viel Anteil
  schlechter als zu wenig: Mit `--gpu 0.75` wich das Modell in langsamen Speicher aus
  (3,4 Tokens/s, 80 s je Vorschlag), mit `--gpu 0.6` war es doppelt so schnell. Vorher mit
  `nvidia-smi` schauen. Nach einem Test wieder freigeben (`lms unload --all`,
  `lms server stop`), sonst bleibt die Grafikkarte belegt.
- **Denkende Modelle:** Muse Glimmer und Qwen denken vor der Antwort oft über 1000 Tokens lang.
  `max_tokens` großzügig setzen (4000), sonst bricht die Antwort ab und das JSON ist ungültig.
  `"reasoning_effort": "low"` in der Anfrage kürzt das Denken auf etwa ein Viertel; `"none"`
  wird ignoriert.
- **Pfadnamen in Tests:** Der Temp-Ordner enthält den Testnamen. Prüfungen wie
  `"bearbeiten" not in seite` schlagen deshalb fehl; auf genaue Stücke prüfen, etwa `href="…"`.
- **UTF-8:** `cli.main()` stellt stdout und stderr fest auf UTF-8, sonst kommen Umlaute bei
  umgeleiteter Ausgabe unter Windows kaputt an.
- **`save_config`** schreibt die ganze `config.yaml` neu und verliert Kommentare. Für Lager-Ordner
  und QR-Adresse immer `set_lager_root` und `set_public_url` nehmen.
- **Pfade unter Windows vergleichen:** `Path("a/IRF") == Path("a/irf")` ist dort wahr. Wo die
  Schreibweise zählt (Umbenennen nur in Groß/Klein), als Text vergleichen (`parts.move_part`).
- **Geöffnete Dateien:** Windows verschiebt keinen Ordner, aus dem eine Datei geöffnet ist.
  `move_part`, `delete_part` und `remove_file` melden das als Fehler und ändern nichts.
- **Kein echtes Netz und kein echtes Fenster in Tests:** Die Fixture `netz` ersetzt Rechnername,
  IP und Namensauflösung. Die Fixture `keine_fenster` (beide in `conftest.py`, für jeden Test)
  lässt jeden Test scheitern, der `dialogs._run_dialog` oder `dialogs.reveal` wirklich aufrufen
  würde. Wer sie braucht, ersetzt sie im Test durch eine Attrappe (Beispiel: Fixture `opened`
  in `test_trash.py`). Ebenso sperrt `kein_sprachmodell` den Weg zu LM Studio (`llm._post`),
  das Starten von `lms`/nvidia-smi (`lmstudio._run`; `lms_path` gilt als nicht vorhanden) und
  das Internet (`websearch._open`, `mouser._post`). Attrappen: `fake_lm` (test_assist.py),
  Fixture `lms` (test_ki_einstellungen.py), Fixture `web` (test_research.py), Fixture `shop`
  (test_mouser.py). Adressen in Tests als Zahl
  (z. B. 93.184.216.34), sonst würde die Prüfung aufs eigene Netz einen Namen auflösen.
- **Leere Formularfelder:** FastAPI ersetzt einen leeren Wert eines `Form(...)` mit Standard
  durch den Standard. Deshalb heißt „Standard des Modells“ im Formular `standard`, nicht "".
- **`lmstudio._loaded_here`** gilt nur im Server-Prozess (was dieser Server geladen hat und
  wie viel Speicher vorher frei war). In Tests mit der Fixture `lms` zurückgesetzt.
- **Explorer-Fenster kommen nicht nach vorn:** Windows lässt den Server (ein Programm im
  Hintergrund) kein Fenster vor den Browser holen. „Im Explorer öffnen“ öffnet das Fenster,
  es liegt aber oft dahinter; die Meldung sagt das. Das Ordner-Auswahlfenster ist davon nicht
  betroffen, weil es selbst „zuoberst“ angelegt wird.
- **`config.yaml` ist nicht mehr in Git:** Ein `git pull` in einem anderen Klon, in dem sie noch
  eingecheckt war, löscht dort die (unveränderte) Datei; das Programm nimmt dann die
  Standardwerte und legt sie beim nächsten Speichern aus der Vorlage neu an. Lukas hat einen
  zweiten, älteren Klon neben dem Projektordner.
- **Reihenfolge von Ordnern:** Windows sortiert Pfade ohne Rücksicht auf Groß/Klein, Linux nicht.
  Wo die Reihenfolge sichtbar ist, ausdrücklich sortieren (`categories.subcategories`).
- **Etiketten-Text:** Die Breite der Schrift wird geschätzt (`labels.CHAR_WIDTH`), nicht
  gemessen. Wer an `fit_text` ändert, misst das Ergebnis im Browser nach (Breite der Zeilen
  gegen die Breite des Textkastens).

## 7a. Im Browser prüfen, ohne das echte Lager anzufassen

```bat
.venv\Scripts\python.exe tools\demo_server.py
```

Das Skript legt in einem neuen Temp-Ordner ein kleines Lager mit eigener `config.yaml` an
(drei Kategorien, zehn Bauteile, darunter Bezeichnungen mit Leerzeichen und zwei
Unterkategorien) und startet den Server auf `http://127.0.0.1:8765`. Mit `--host 0.0.0.0`
ist er auch vom Handy erreichbar, mit `--port` auf einem anderen Port.

Für den Browser-Bereich der Claude-App gehört dazu eine `.claude/launch.json` (steht in
`.gitignore`, wird also nicht eingecheckt):

```json
{
  "version": "0.0.1",
  "configurations": [
    {
      "name": "lager-demo",
      "runtimeExecutable": ".venv/Scripts/python.exe",
      "runtimeArgs": ["tools/demo_server.py", "--port", "8765"],
      "port": 8765
    }
  ]
}
```

Was sich bewährt hat:

- **Handy-Breite 375 px einstellen** und je Seite prüfen, dass nichts seitlich überläuft
  (`document.documentElement.scrollWidth - window.innerWidth` muss 0 sein).
- **Nachmessen statt nur ansehen:** Bildschirmfotos des Browser-Bereichs schlagen manchmal
  fehl. Verlässlich ist, das Ergebnis im Seiteninhalt abzufragen (Texte, Adressen, Maße).
- **Dateiauswahl nachstellen:** Ein Dateifeld lässt sich per Skript füllen
  (`DataTransfer` mit `File`-Objekten, dann ein `change`-Ereignis auslösen). So wurde das
  Hochladen mit Fortschritt geprüft.
- **Druckbild der Etiketten:** Edge ohne Fenster mit `--headless --print-to-pdf=…` erzeugt
  das PDF, wie es der Druckdialog täte.
- **Nach Code-Änderungen den Test-Server neu starten.**
- **Das Ordner-Auswahlfenster** erscheint beim Prüfen wirklich auf dem Bildschirm von Lukas.
  Nur prüfen, wenn es nötig ist, und das Fenster danach wieder schließen.

## 8. Geprüft und nicht geprüft

- **Geprüft:** `pytest` → 625 Tests bestehen (darunter Mouser 52, Recherche 32, Fotos 35,
  „gibt es schon“ und Notizen 25, Lagerfächer 26). Das PDF-Lesen wird mit einem im Test
  erzeugten echten PDF geprüft.
- **0.18.0 geprüft (2026-12-25):** `pytest` 736. Im Wegwerf-Lager (`--mouser`): bei 1280 px
  Menü links, aktiver Eintrag auf Startseite, Lager und Einstellungen richtig, kein Fußteil,
  kein Überlauf; Knopfzeile rot, gelb, gelb, grün. Bei 375 px kein Menü, Kopfzeile wie
  bisher, alle vier Knöpfe in einer Zeile, der grüne speichert. Keine Fehler im
  Server-Protokoll. **Nicht geprüft:** Drucken der Etiketten mit dem neuen Gerüst (nur die
  Regel in `style.css`); helles Design; an Lukas' Lager.
- **0.17.0 geprüft (2026-12-25):** `pytest` 733. Mit echtem Mouser (`--mouser`): Prüfseite
  ohne Erklärkasten; Knopfzeile am Seitenende, am PC (1024 px) eine Zeile, bei 375 px zwei
  Reihen; „Bauteil aktualisieren“ aus der Zeile speichert; Klick auf „ohne Mouser“ zeigt die
  Seite mit dem Suchbegriff; mit „NE555P“ statt „NE555“ entstand ein neuer Vorschlag ohne
  Mouser; Fußteil nur auf der Startseite. Kein Überlauf, keine Fehler im Server-Protokoll.
  **Nicht geprüft:** mit Fotos und KI im Browser (nur in Tests); an Lukas' Lager.
- **0.16.0 geprüft (2026-12-25):** `pytest` 730 (Neu ergänzen 20). Mit echtem Mouser
  (`--mouser`, 375 px): vier Knöpfe in zwei Reihen, Seite „neu ergänzen“, Prüfseite mit
  „bisher“-Kasten und „Bauteil aktualisieren“; IRLZ44N wurde zu IRLZ44NPBF mit Produktbild
  und Datenblatt, Alias, Lagerfach und Menge blieben. Kein Überlauf, keine Fehler in Konsole
  und Server-Protokoll. **Nicht geprüft:** an Lukas' Lager; mit KI (Gemini oder lokal) über
  den Server; das abgewählte Bild-Häkchen im Browser (nur in Tests).
- **0.15.0 geprüft (2026-12-25):** `pytest` 710 (Gemini 47). Seite „KI und Websuche“ bei
  375 px mit `--gemini-ansicht` (Auswahl, Stand, Warnung ohne lokale KI, Modellwahl, kein
  Überlauf, Schlüssel nirgends sichtbar). Mit dem Platzhalter-Schlüssel ging eine echte
  Anfrage an Google hinaus: abgelehnt („lehnt den Schlüssel für Gemini ab“).
  **Echter Lauf mit dem Schlüssel von Lukas** (fünf einzelne Anfragen, eine je Aufgabe,
  `gemini-3.5-flash-lite`): Schema angenommen, Antworten in 0,6 bis 2,2 s, Testetikett
  vollständig gelesen (KONZEPT.md §6d). `gemini-3.8-flash` und `gemini-helium` waren an dem
  Tag überlastet oder antworteten nicht; deshalb ist Flash-Lite die Vorgabe.
  **Nicht geprüft:** ein ganzer Vorschlag über den Server mit Gemini, die Fehlerantwort bei
  erreichtem Tageslimit und der Wechsel auf die lokale KI mit dem echten LM Studio (Modell
  laden, während Gemini Pause macht).
- **0.14.0 geprüft (2026-12-25):** `pytest` 663 (Bauteilbild 33, Mouser 57). Mit echtem
  Mouser (`--mouser`, 375 px): Vorschlag NE555P lädt das Produktbild (WebP, 150 × 150),
  nach dem Speichern steht es in der Trefferliste (56 px) und oben auf der Bauteilseite;
  „Foto aufnehmen“ lädt ein verkleinertes Foto hoch, „Als Bild“ macht es zum Bauteilbild,
  das bisherige heißt dann `foto-1.webp`. Kein Überlauf, keine Fehler in Konsole und
  Server-Protokoll. **Nicht geprüft:** „Foto aufnehmen“ mit der Kamera eines echten Handys.
- **0.13.0 im Browser geprüft (2026-12-25, 375 px, Wegwerf-Lager):** Feld „Lagerfach
  (optional)“ im Textformular; Foto-Ablage mit Lagerfach-Feld (übernimmt den Wert aus dem
  Textformular, Kasten 275 px hoch); Liste der Vorschläge zeigt das Fach; Prüfseite mit
  vorbelegtem Lagerfach. Mit `--mouser` (echter Schlüssel): „Erneut vorbereiten“ und „ohne
  Mouser“ stehen nebeneinander; „ohne Mouser“ legt einen neuen Vorschlag ohne Händlerwerte
  an, das Lagerfach bleibt, danach heißen die Knöpfe „Erneut mit Mouser“ und „ohne
  Mouser“. Kein Überlauf, keine Fehler in Konsole und Server-Protokoll. **Nicht mit echten
  Diensten geprüft:** der Neustart ab dem Foto mit echtem Modell und SearXNG (nur mit
  Attrappen).
- **0.12.0 im Browser geprüft (2026-12-23, 375 px, Wegwerf-Lager):** Seite „Lagerfächer“,
  Startseite mit `?fach=A-03` (Filterzeile, Kategorien bleiben im Fach), kein Überlauf.
  Foto-Ablage mit zwei Fotos: kein Herunterzählen, drei Knöpfe in einer Zeile, Kasten
  222 px hoch, „Vorschlag erstellen“ schickt ab und leitet weiter. Keine Fehler in Konsole
  und Server-Protokoll.
  PDF-Lesen wird mit einem im Test erzeugten echten PDF geprüft.
- **Mouser mit echtem Schlüssel geprüft (2026-12-23):** die Suche für neun Eingaben
  (Ergebnisse in KONZEPT.md §6d „Mouser“); im Browser bei 375 px mit
  `tools/demo_server.py --mouser`: Auswahlliste, „Übernehmen“ (lädt das Datenblatt von
  Mouser, 230 kB), Umentscheiden, „kein passendes Teil“, Seite „KI und Websuche“; kein
  Überlauf, keine Fehler in Konsole und Server-Protokoll. Dazu ein ganzer Durchlauf mit
  KI, Mouser und SearXNG (`--ki`), Zeiten in KONZEPT.md §6d.
- **Mit echtem LM Studio geprüft (2026-11-27, `--ki`, 375 px):** Ohne geladenes Modell lud der
  Server Muse Glimmer selbst mit 65 % (Vorschlag samt Laden 40 s); die Seite „KI und
  Websuche“ zeigte danach den richtigen Stand; Wechsel auf Gemma auf der Seite entlud Muse,
  der nächste Vorschlag lud Gemma ganz auf die Grafikkarte (samt Laden 20 s). Danach alles
  entladen und LM Studio gestoppt.
- **Foto als Eingabe geprüft (2026-12-23, `--ki`, 375 px):** mit einem nachgebauten
  Tütenetikett als Bild. Knopf neben „Vorschlag erstellen“, Vorschaubild, Herunterzählen,
  zweites Foto dazu, Weiterleitung mit Meldung, Liste („Foto“, dann der Suchbegriff),
  Prüfseite mit Foto und gelesenem Text. Muse Glimmer las alle Zeilen richtig (33 s);
  ganzer Vorschlag in 2 min 30 s. Ebenso geprüft: Hinweis „gibt es schon“ beim Tippen,
  hohes Notizen-Feld. Kein Überlauf, keine Fehler in Konsole und Server-Protokoll.
- **Recherche mit echten Diensten geprüft** (2026-11-29 und 2026-12-23: SearXNG mit Docker,
  Datenblätter laden und lesen); Ergebnisse in KONZEPT.md §6d.
- **Mit echtem Modell geprüft für 0.9.0 (2026-11-27, Wegwerf-Lager mit `--ki`, 375 px):** drei
  Bauteile im Hintergrund vorbereitet (Liste „wartet“ → „in Arbeit“ → „bereit zum Prüfen“),
  Hinweise der KI auf der Prüfseite, Knopf übernimmt einen Suchbegriff als Bezeichnung und
  blendet die alte Herkunft aus. Zeiten und Antworten in KONZEPT.md §6d. Danach Modell
  entladen und LM-Studio-Server gestoppt.
- **Im Browser geprüft nach Lukas' Rückmeldung (375 px, dunkel, Wegwerf-Lager):** drei Bauteile
  hintereinander eingegeben, nur getippt und Enter (das Feld behält den Fokus); Liste mit
  Stand, Zahl am Plus; ein künstlich zurückgehaltener Vorschlag stand auf „wartet“, nach dem
  Freigeben stellte sich die Liste nach 7 s von selbst auf „bereit zum Prüfen“ um (ohne die
  Seite neu zu laden) und fragte danach nicht mehr nach; Vorschlag prüfen und anlegen. Die
  alte style.css nachgestellt: vorher riesige schwarze Symbole, jetzt kleine. Danach (D29):
  Bauteil von Hand anlegen → Startseite mit „„BC547“ ist angelegt.“ und Link; löschen und im
  Papierkorb wiederherstellen → Startseite mit „… ist aus dem Papierkorb zurück.“ Keine
  Fehler in Konsole und Server-Log.
- **Im Browser geprüft für 0.8.0 (375 px, hell und dunkel, Wegwerf-Lager):** Kasten
  „Automatisch ergänzen“ auf `/neu`, Vorschlag erstellen, Seite „Vorschlag prüfen“ mit Herkunft
  unter der Bezeichnung, Bezeichnung und Kategorie ändern und „Bauteil anlegen“ (führt zur
  Bauteilseite), Vorschlag verwerfen mit Meldung und Link, Papierkorb zeigt „Vorschlag“,
  Wiederherstellen führt zurück zum Vorschlag, Liste „Offene Vorschläge“. Nichts läuft über,
  keine Fehler in der Konsole.
- **Im Browser geprüft für 0.7.0 (375 px und 900 px, hell und dunkel, Wegwerf-Lager):** drei
  Knöpfe auf der Bauteilseite (am Handy 109 px breit, Symbol über dem Wort, nichts läuft über;
  breit nebeneinander), Umbenennen mit Meldung, Rückfrage-Seite und Löschen mit Link zum
  Papierkorb, Datei löschen, Papierkorb-Seite mit zwei Einträgen, Wiederherstellen von Bauteil
  und Datei mit Meldung, Zahl der Einträge im Fußbereich. „Im Explorer öffnen“ einmal echt
  ausgelöst: Das Fenster öffnet den richtigen Ordner, liegt aber hinter dem Browser.
- **Im Browser geprüft (375 px Breite, Wegwerf-Lager):** neues Bauteil mit Unterkategorie (die
  Auswahl folgt der Kategorie), Bauteilseite, Hochladen gleich nach der Auswahl mit laufendem
  Balken (60-MB-Datei) und Meldung, Fehlerfall leere Datei, Datei löschen mit Rückfrage,
  Umbenennen und Verschieben mit Meldung, alte Adresse leitet weiter, Bauteil löschen,
  Etiketten-Seite (kein Überlauf; alle Bezeichnungen passen bei „Klein“ und „Mini“ in ihren
  Kasten). Das Ordner-Auswahlfenster öffnet sich über den anderen Fenstern; Abbrechen und
  Auswahl kommen im Eingabefeld an.
- **Von Lukas am Handy geprüft (Stand 0.5.0):** Seiten öffnen, PDF öffnen, QR-Code lesen.
- **Nicht geprüft:** 0.7.0 bis 0.11.0 bei Lukas an seinem Lager und am echten Handy (die
  Auswahlliste von Mouser hat er noch nicht gesehen). **Die Kamera am echten Handy:** Der
  Foto-Knopf wurde nur im Browser am PC ausgelöst (Datei statt Kamera); ob Android und
  iPhone die Kamera öffnen und nach „OK“ zur Seite zurückkehren, muss Lukas ausprobieren.
  Fotos echter Bauteile (Gravur, kleine Gehäuse) hat das Modell noch nicht gesehen.
  `lager draft pick` und `lager draft retry` nur in Tests; die
  Grenze von Mouser (30 Anfragen je Minute) bei vielen Vorschlägen hintereinander; die
  Funktionen aus 0.6.0 am echten Handy; die Dateiauswahl über den echten
  Dateidialog (nur per Skript ausgelöst); Umbenennen oder Löschen, während eine Datei des
  Bauteils geöffnet ist (die Fehlermeldung ist vorgesehen, aber nicht ausgelöst worden); ein
  Ausdruck auf Papier mit den neuen dreizeiligen Bezeichnungen; das Auswahlfenster unter Linux;
  ein Lager mit mehreren tausend Bauteilen; Linux insgesamt.

### Bekannte Grenzen

Nichts davon ist ein Fehler im heutigen Gebrauch; es sind die Stellen, an denen ein größeres
Lager oder ein neuer Wunsch zuerst anstößt.

- **Jede Änderung liest das ganze Lager neu ein** (`_rebuild` im Server, `_refresh_index` in
  der CLI). Bei zehn Bauteilen dauert das Millisekunden; bei mehreren tausend, besonders auf
  einem Netzlaufwerk, wird es spürbar. Abhilfe: nur das geänderte Bauteil im Index ersetzen.
- **`parts.find_part_dir` durchsucht die Ordner** (`rglob`) statt den Index zu fragen. Gleiche
  Folge bei großen Lagern.
- **Groß/Klein in der Suche nur für ASCII:** SQLite kennt `lower()` und `COLLATE NOCASE` nur
  für A–Z. Der Suchtext wird in Python kleingeschrieben und findet Umlaute; die Adresse
  `/p/<Bezeichnung>` findet eine Bezeichnung mit Umlaut aber nur in genau ihrer Schreibweise.
- **Die Schriftbreite auf Etiketten ist geschätzt**, nicht gemessen (`labels.CHAR_WIDTH`).
  Die Schätzung ist vorsichtig; sehr breite Zeichenfolgen könnten trotzdem knapp werden.
- **Hochladen:** höchstens 200 MB je Datei, alle Dateien einer Auswahl in einer Anfrage.
  Bricht die Verbindung ab, ist nichts gespeichert. Beim Anlegen eines Bauteils (`/neu`)
  gibt es noch keinen Fortschrittsbalken.
- **Das Ordner-Auswahlfenster belegt einen Arbeitsfaden des Servers**, solange es offen ist
  (höchstens zehn Minuten), und es kann immer nur eines offen sein.
- **Kein Schutz gegen fremde Webseiten (CSRF)** und ohne `write_token` kein Schutz im WLAN.
  Für das private Netz so entschieden (D13); vor einem Betrieb außerhalb davon neu bewerten.
- **Der Vorschlag für die QR-Adresse** wird einmal je Serverstart ermittelt.
- **Papierkorb:** wächst, bis Lukas ihn im Explorer leert. Endgültig löschen gibt es im
  Programm bewusst nicht. Eine Datei kommt nur in den alten Bauteil-Ordner zurück; wurde das
  Bauteil inzwischen umbenannt oder verschoben, steht am Eintrag, dass es im Explorer geht.
- **Der Fußbereich zählt den Papierkorb bei jedem Seitenaufruf** (ein Blick in die Zeit-Ordner).
  Bei sehr vielen Einträgen ließe sich das zwischenspeichern. Ebenso liest jede Seite alle
  offenen Vorschläge für die Zahl am Plus.
- **Vorschläge vorbereitet werden nur, solange der Server läuft** (oder mit `lager draft new`
  in der CLI). Nach einem Neustart macht der Arbeiter mit den wartenden weiter. Eine
  abgebrochene Bearbeitung beginnt erst nach 30 Minuten neu (Sperre verfällt); bei den
  heutigen Stufen dauert eine Bearbeitung Millisekunden, mit KI-Recherche später Minuten.
- **Ein Vorschlag „in Arbeit“ lässt sich nicht verwerfen,** nur abbrechen; „Abbrechen“ wirkt
  nach dem laufenden Schritt (eine Anfrage an die KI läuft zu Ende).
- **Grenzen der Recherche:** ausführlich in KONZEPT.md §6d „Grenzen der Recherche“ (nur
  Hersteller und Beschreibung, nur wörtliche Belege, ersten 6 PDF-Seiten, keine
  Texterkennung, gesperrte Händlerseiten, Wahl des Datenblatts durch die KI).

## 9. Nächste Schritte

In dieser Reihenfolge, jeweils erst nach Absprache mit Lukas. Zu jedem Punkt steht, woran
man erkennt, dass er fertig ist.

1. **Automatisch ergänzen weiterbauen** (KONZEPT.md §6d). Stand:

   - **Schritt 1, Grundgerüst „Vorschlag“: fertig** (0.8.0). Jeder weitere Schritt ist eine
     Stufe in `drafts.STAGES` und füllt `draft.yaml` (Werte mit `source`, Dateien in den
     Ordner des Vorschlags); Seite, Speichern und Verwerfen sind schon da.
   - **Schritt 3, Hinweise der KI: fertig** (0.9.0).
   - **Schritt 2, Mouser: fertig** (0.10.0, D35). Der Schlüssel für die Search API steht nur
     in der lokalen `config.yaml` (nie ausgeben). Stand und Regeln in KONZEPT.md §6d „Stand:
     Mouser“, Testergebnisse unter „Mouser“ am Ende von §6d. DigiKey kommt später.
   - **Modelle: getestet** in der Nacht vom 26. auf den 27.11. (Gemma 4 12B, Muse Glimmer,
     Qwen 3.8 27B, je zwei Denkstufen). Tabelle und Beobachtungen in KONZEPT.md §6d. Kurz: alle
     belegen sauber und finden mit Suche das Hersteller-Datenblatt; Gemma ist fünfmal so
     schnell, meldet aber immer „hoch“ und lag einmal beim Bild falsch. **Empfehlung: Muse
     Glimmer mit Denkstufe „niedrig“** (rund 20 s je KI-Schritt), Gemma als schnelle Wahl.
     Die Rohberichte lagen nur im Scratchpad der Sitzung; ein neu geladenes Modell lässt sich
     mit `probelauf.py reihe` nachtesten.

   - **Schritt 6, Foto als Eingabe: fertig** (0.11.0, D36), siehe KONZEPT.md §6d „Stand: Foto
     als Eingabe“. Offen: Probe am echten Handy mit echten Bauteilen (§8), der Strichcode
     auf der Händlertüte.
   **Als Nächstes, nach Absprache mit Lukas:**
   - **Rückmeldung zur Foto-Funktion einarbeiten,** sobald Lukas sie am Handy benutzt hat
     (Zahl der Fotos, Lesbarkeit echter Bauteile, Ablage auf dem Handy).
   - **Desktop-Layout: erste Fassung** (0.18.0, D45), siehe KONZEPT.md §6d „Stand: Symbol-Knöpfe
     und Desktop-Layout“. Als Nächstes Rückmeldung von Lukas einholen: Was soll auf der
     Startseite stehen? Soll der PC auf der Startseite statt im Lager landen? Soll die Breite
     am PC besser genutzt werden (die Inhaltsspalte ist weiter 720 px)?
   - **Prüfseite entschlackt: fertig** (0.17.0, D43), siehe KONZEPT.md §6d „Stand: Prüfseite
     entschlackt“. Lukas will weitere kleine Design-Entscheidungen angehen; offen ist z. B. die
     lange Trefferliste von Mouser (bei „NE555“ rund 2000 px am Handy vor den Werten).
   - **Neu ergänzen: fertig** (0.16.0, D42), siehe KONZEPT.md §6d „Stand: vorhandenes Bauteil neu
     ergänzen“. Offen: Rückmeldung von Lukas (reichen die Möglichkeiten für ein anderes Bild?).
   - **Gemini als KI: gebaut** (0.15.0, D41), siehe KONZEPT.md §6d „Stand: Gemini“. Der
     Schlüssel ist eingetragen und die fünf Aufgaben sind echt geprüft. Offen: ein erreichtes
     Tageslimit beobachten und `gemini._limit` daran nachschärfen (§8).
   - **Bauteilbild: fertig** (0.14.0, D40), siehe KONZEPT.md §6d „Stand: Bauteilbild“. Offen:
     Rückmeldung von Lukas (Größe in der Liste, leere Plätze, Qualität der Bilder von Mouser).
2. **Rückmeldung von Lukas zu 0.7.0 bis 0.13.0 einarbeiten,** sobald er die Knöpfe, den
   Papierkorb und „Automatisch ergänzen“ mit KI und Mouser an seinem Lager benutzt hat.
   Eine Frage dazu: Soll ein genauer Treffer zu einem Suchbegriff der KI von selbst
   übernommen werden (heute nur Auswahlliste, D35)?
3. **Nur falls Lukas es möchte: endgültig löschen im Programm** (einzelne Einträge oder den
   ganzen Papierkorb). Nicht umkehrbar: nur mit ausdrücklicher Bestätigung auf einer eigenen
   Seite. Bis dahin geht es bewusst nur im Explorer (D22).
4. **Umgebungsvariable für eine andere `config.yaml`**, damit sich die CLI gefahrlos gegen ein
   Wegwerf-Lager ausprobieren lässt (heute zeigt die CLI im Projektordner immer auf Lukas'
   Lager). Fertig, wenn `tools/demo_server.py` und ein Test sie nutzen.
5. **Kategorien und Unterkategorien im Web verwalten:** umbenennen (Kategorie: nur der
   Anzeigename in `categories.yaml`; Unterkategorie: der Ordner), leere löschen. Eine
   Kategorie-ID zu ändern hieße, den Ordner umzubenennen; das ändert alle Pfade darunter und
   braucht eine eigene Entscheidung.
6. **Kleinigkeiten:** Fortschrittsbalken auch auf `/neu`; Favicon; Index nur für geänderte
   Bauteile aktualisieren (siehe „Bekannte Grenzen“), sobald ein Lager dafür groß genug ist.
7. **Phase 3b: HTTPS**, damit Kamera-Scanner in der Seite und Startbildschirm möglich werden.
   Vorher mit Lukas klären, wie das Zertifikat entstehen soll (selbst erzeugt und am Handy
   als vertrauenswürdig eingetragen, oder ein Rechner davor, der HTTPS übernimmt). Die schon
   gedruckten Etiketten zeigen auf `http://…`; eine Umstellung der Adresse macht sie ungültig,
   wenn `http` nicht weiter angeboten oder weitergeleitet wird.
8. **Phase 5 und 6** und Idee B wie in `KONZEPT.md` §10 beschrieben (Phase 4, MCP, ist
   Schritt 7 von „Automatisch ergänzen“).

## 10. Offene Fragen an Lukas

- **Test-Bauteile im Beispiel-Lager:** Unter `lager/microcontroller/` liegen drei Bauteile aus
  Lukas' Test, eines mit einem Datenblatt eines Herstellers. Sie sind nicht eingecheckt. Sollen
  sie ins Beispiel-Lager oder wieder weg?
- **Lagerfach beim Erstellen:** Soll das zuletzt eingetragene Fach für das nächste Bauteil
  stehen bleiben (heute ist das Feld nach jedem Vorschlag leer)?
- **Ohne Mouser:** Soll „Erneut vorbereiten“ (ohne Zusatz) bei Foto-Vorschlägen ebenfalls
  beim Foto anfangen? Heute lässt es die Stufen am selben Vorschlag noch einmal laufen und
  liest das Foto nicht neu.
- **Foto als Eingabe:** Reichen
  vier Fotos? Soll der Knopf auch in die Kopfzeile? Soll am Handy auch die Galerie gehen
  (heute öffnet der Knopf nur die Kamera)?
- **Desktop-Layout:** Inhalt der Startseite; ob `/` am PC zur Startseite führen soll; ob der
  Papierkorb im Menü zu „Lager“ oder zu „Einstellungen“ zählt (jetzt: Lager); ob das
  Symbol für „ohne Mouser“ passt.
- **Neu ergänzen:** Soll die Recherche bei Bauteilen ohne Mouser-Treffer auch ein Bild im Netz
  suchen? Sollen mehrere Bauteile auf einmal neu ergänzt werden können (z. B. alle ohne Bild)?
- **Laufendes System:** Soll die Kopie, aus der Lukas den Server startet, unabhängig werden
  (eigene `.venv`, eigene `config.yaml`), oder soll der Server künftig direkt aus dem
  Projektordner gestartet werden? Heute läuft Ersteres dem Anschein nach, Letzteres wirklich.
- **Gemini:** Welches Modell auf Dauer? Soll der Vorschlag sichtbar machen, welche KI ihn
  vorbereitet hat (heute nur am Modellnamen und im Fortschritt)? Ist die Klausel in
  Googles Bedingungen für Nutzer im EWR für Lukas in Ordnung (KONZEPT.md §6d)?
- **Bauteilbild:** Sollen Bauteile ohne Bild in der Liste einen leeren Platz behalten (heute
  ja, sobald ein Bauteil der Liste ein Bild hat)? Sollen für die Liste verkleinerte
  Fassungen erzeugt werden (bräuchte das Paket Pillow)? Soll die Recherche bei Teilen ohne
  Mouser-Treffer ein Bild im Netz suchen?
- **Automatisch ergänzen** (KONZEPT.md §6d): Welche Händler-Schlüssel später (DigiKey)? KiCad-Dateien von LCSC (`easyeda2kicad`, nur privat)
  nutzen? Soll die Herkunft (z. B. Datenblatt-Link) beim gespeicherten Bauteil in der
  `part.yaml` bleiben?
- Soll das Gerät im Router nach dem Dienst heißen (z. B. `lager`), bevor viele Etiketten
  gedruckt werden?
- Soll der Server dauerhaft im WLAN lauschen (`server.host: "0.0.0.0"` in der `config.yaml`)?
- Auf welchem Gerät läuft der Server später (dieser PC oder ein eigener Linux-Rechner)?
- Endgültige Kategorien und ein Schema für Lagerfächer (z. B. „A-03-2“)?
- Soll es HTTPS geben (nötig für Kamera-Scanner und Startbildschirm)?

## 11. Daten im Beispiel-Lager

`lager/` enthält eingecheckt drei Test-Bauteile: `IRLZ44N`, `223-0.1W` und `BC525` (von Lukas
über das Web angelegt, Beschreibung „Transistor 42V 0,2A“). Für `BC525` wurde kein Datenblatt
gefunden; die Angaben sind deshalb nicht ergänzt. Mengen stehen auf 0. Nichts davon ist ein
echter Bestand. Lukas' eigenes Lager liegt außerhalb des Projektordners.
