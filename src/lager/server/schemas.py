"""Antwort-Formate der REST-API (daraus entsteht die OpenAPI-Beschreibung).

Die Felder entsprechen genau dem, was die CLI mit --json ausgibt.
"""
from typing import Dict, List, Optional, Union

from pydantic import BaseModel


class Health(BaseModel):
    status: str
    version: str


class FileEntry(BaseModel):
    path: str
    kind: str
    ext: str
    size: int
    mtime: str


class Part(BaseModel):
    part: str
    name: str
    manufacturer: str
    category: str
    category_label: str
    subcategory: str
    path: str
    quantity: int
    unit: str
    location: str
    notes: str
    image: str = ""  # Bauteilbild, relativ zum Bauteil-Ordner (z. B. images/bild.jpg); leer = keines
    aliases: List[str]
    tags: List[str]
    files: List[FileEntry]


class PartImage(BaseModel):
    path: str  # Pfad eines Bildes im Bauteil-Ordner, z. B. images/foto-2.jpg


class ExistingPart(Part):
    match: str  # part (gleiche Bezeichnung) | alias (trägt diesen Alias) | similar (beginnt gleich)
    matched: str  # der Name, der passte


class ExistingResult(BaseModel):
    anzahl: int
    treffer: List[ExistingPart]


class NewPart(BaseModel):
    part: str
    category: str
    subcategory: str = ""  # Ordner in der Kategorie, z. B. "Shields"; wird bei Bedarf angelegt
    name: str = ""
    manufacturer: str = ""
    quantity: int = 0
    unit: str = "Stk"
    location: str = ""
    aliases: List[str] = []
    tags: List[str] = []
    notes: str = ""


class PartChanges(BaseModel):
    """Nur die mitgeschickten Felder werden geändert.

    `part` benennt das Bauteil um, `category` und `subcategory` verschieben es.
    """

    part: Optional[str] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    name: Optional[str] = None
    manufacturer: Optional[str] = None
    quantity: Optional[int] = None
    unit: Optional[str] = None
    location: Optional[str] = None
    aliases: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    notes: Optional[str] = None


class NewCategory(BaseModel):
    id: str
    label: str = ""


class UploadResult(BaseModel):
    hinzugefuegt: List[str]
    fehler: List[str]
    teil: Part


class PartDeleteResult(BaseModel):
    geloescht: str  # Bezeichnung des Bauteils
    papierkorb: str  # neuer Ort, relativ zum Lager-Root


class FileDeleteResult(BaseModel):
    geloescht: str  # Pfad der Datei im Bauteil-Ordner
    papierkorb: str  # neuer Ort, relativ zum Lager-Root
    teil: Part


class DraftField(BaseModel):
    value: Union[str, List[str]]  # Liste bei aliases und tags
    # Herkunft: kind (input | api | library | web | ai), dazu name, url, quote. Leer = keine.
    source: Dict[str, str]


class DraftFile(BaseModel):
    path: str  # relativ zum Ordner des Vorschlags
    size: int
    source: Dict[str, str]


class DraftAi(BaseModel):
    """Hinweise der KI ohne Beleg (Suchbegriffe und Einordnung); füllen keine Felder."""

    model: str = ""
    at: str = ""  # ISO 8601, UTC
    seconds: float = 0
    search_terms: List[str] = []
    kind: str = ""  # part (Händlerteil) | module (Modul, No-Name) | generic (nur Wert)
    main_chips: List[str] = []
    manufacturer: str = ""
    package: str = ""
    description: str = ""
    confidence: str = ""  # high | medium | low (Selbsteinschätzung der KI)
    note: str = ""  # z. B. „Die KI ist nicht eingerichtet“


class DraftResearchRead(BaseModel):
    url: str
    title: str = ""
    accepted: List[str] = []  # übernommene Felder (manufacturer, name)


class DraftResearchRejected(BaseModel):
    field: str
    value: str
    url: str
    reason: str  # warum der Beleg nicht reicht


class DraftResearch(BaseModel):
    """Recherche im Netz (SearXNG) mit Belegprüfung."""

    at: str = ""
    queries: List[str] = []
    hits: List[Dict[str, str]] = []  # [{url, title}]
    datasheet: Optional[Dict[str, str]] = None  # {url, file}
    read: List[DraftResearchRead] = []
    rejected: List[DraftResearchRejected] = []
    note: str = ""


class DraftPhoto(BaseModel):
    """Fotos als Eingabe: was die KI darauf gelesen hat (ohne Beleg)."""

    files: List[str] = []  # relativ zum Ordner des Vorschlags, z. B. images/foto-1.jpg
    read: List[str] = []  # gelesene Beschriftung, Zeile für Zeile
    term: str = ""  # Suchbegriff daraus; leer, wenn nichts zu erkennen war
    seen: str = ""  # was zu sehen ist, in wenigen Worten
    confidence: str = ""  # high | medium | low
    model: str = ""
    at: str = ""
    seconds: float = 0
    note: str = ""


class DraftMouserCandidate(BaseModel):
    number: str  # Bestellnummer des Herstellers
    mouser_number: str = ""
    manufacturer: str = ""
    description: str = ""
    category: str = ""  # Kategorie bei Mouser
    url: str = ""  # Produktseite
    datasheet_url: str = ""
    image_url: str = ""  # Produktbild bei Mouser
    exact: bool = False  # Bestellnummer passt genau zu einem Suchbegriff


class DraftMouser(BaseModel):
    """Suche bei Mouser. Ein Treffer gilt erst, wenn er übernommen ist (exact oder chosen)."""

    at: str = ""
    terms: List[str] = []  # womit genau gesucht wurde
    match: str = ""  # exact (übernommen) | choice (Auswahlliste) | chosen (von Lukas gewählt) | none
    selected: str = ""  # Mouser-Nummer des übernommenen Treffers
    candidates: List[DraftMouserCandidate] = []
    total: int = 0  # Treffer der Stichwortsuche insgesamt
    datasheet: Optional[Dict[str, str]] = None  # {url, file}
    image: Optional[Dict[str, str]] = None  # {url, file}: geladenes Produktbild
    note: str = ""


class DraftChoice(BaseModel):
    number: str  # Mouser-Nummer oder Bestellnummer eines Treffers der Auswahlliste


class DraftLogEntry(BaseModel):
    at: str  # ISO 8601, UTC
    text: str


class Draft(BaseModel):
    id: str  # Name des Ordners unter _entwuerfe, z. B. 20261127T091500Z
    created: str  # ISO 8601, UTC
    updated: str  # letzte Änderung des Stands, ISO 8601, UTC
    status: str  # queued (wartet) | running (in Arbeit) | ready (bereit zum Prüfen) | failed
    error: str  # Grund bei failed, sonst leer
    input: str  # was eingegeben wurde; bei Fotos der Suchbegriff, den die KI gelesen hat
    title: str = ""  # Name für Listen: die Eingabe, sonst „Foto“
    image: str = ""  # Datei des Vorschlags, die beim Speichern das Bauteilbild wird
    location: str = ""  # Lagerfach, das beim Erstellen mitgegeben wurde (kein Vorschlag)
    skip: List[str] = []  # ausgelassene Stufen, z. B. ["mouser"]
    target: str = ""  # vorhandenes Bauteil, das dieser Vorschlag überarbeitet; leer = neues Bauteil
    path: str  # relativ zum Lager-Root
    fields: Dict[str, DraftField]  # part, category, subcategory, name, manufacturer, aliases, tags, notes
    files: List[DraftFile]
    ai: Optional[DraftAi] = None  # None, solange die KI-Stufe noch nicht gelaufen ist
    photo: Optional[DraftPhoto] = None  # None bei einer getippten Eingabe
    mouser: Optional[DraftMouser] = None  # None, solange Mouser nicht gefragt wurde
    research: Optional[DraftResearch] = None  # None, solange die Recherche nicht gelaufen ist
    log: List[DraftLogEntry] = []  # Schritte beim Vorbereiten


class DraftList(BaseModel):
    ordner: str  # Ordner der Vorschläge (absolut)
    anzahl: int
    eintraege: List[Draft]


class NewDraft(BaseModel):
    input: str = ""  # Name, Bestellnummer oder Suchbegriff; mit `part` darf es fehlen
    location: str = ""  # Lagerfach gleich mitgeben; steht beim Prüfen schon im Formular
    part: str = ""  # Bezeichnung eines vorhandenen Bauteils: Vorschlag zu dessen Überarbeitung


class DraftRetry(BaseModel):
    input: str  # der Suchbegriff für den neuen Versuch (auch derselbe wie bisher)
    skip: List[str] = []  # Stufen auslassen; möglich: ["mouser"] (dann füllen Recherche und KI alles)


class DraftRestart(BaseModel):
    skip: List[str] = []  # Stufen auslassen; möglich: ["mouser"]


class DraftDiscardResult(BaseModel):
    verworfen: str  # ID des Vorschlags
    papierkorb: str  # Ort im Papierkorb, relativ zum Lager-Root


class TrashEntry(BaseModel):
    id: str  # Name des Zeit-Ordners im Papierkorb, z. B. 20261126T205502Z
    kind: str  # part | file | draft (verworfener Vorschlag)
    name: str  # Bezeichnung des Bauteils, Name der Datei bzw. Eingabe des Vorschlags
    part: str  # Bauteil, zu dem der Eintrag gehört(e); bei einem Vorschlag leer
    path: str  # alter Platz im Lager
    deleted_at: str  # ISO 8601, UTC
    location: str  # jetziger Ort, relativ zum Lager-Root
    problem: str  # warum er sich nicht zurückholen lässt; leer = es geht


class TrashList(BaseModel):
    papierkorb: str  # Ordner des Papierkorbs (absolut)
    anzahl: int
    eintraege: List[TrashEntry]


class TrashRestoreResult(BaseModel):
    wiederhergestellt: str  # neuer Ort, relativ zum Lager-Root
    eintrag: TrashEntry
    teil: Optional[Part] = None


class SearchResult(BaseModel):
    suche: str
    kategorie: str
    fach: str = ""  # Lagerfach, auf das die Suche beschränkt war
    anzahl: int
    treffer: List[Part]


class Location(BaseModel):
    location: str  # Lagerfach, wie es am Bauteil steht
    parts: int  # Zahl der Bauteile in genau diesem Fach
    names: List[str]  # die ersten Bezeichnungen darin


class LocationList(BaseModel):
    anzahl: int
    faecher: List[Location]
    ohne_fach: int  # Bauteile ohne Lagerfach


class Category(BaseModel):
    id: str
    label: str
    listed: bool
    parts: int
    subcategories: List[str] = []  # Ordner in der Kategorie, die kein Bauteil sind


class IndexWarning(BaseModel):
    pfad: str
    grund: str


class RebuildResult(BaseModel):
    aktion: str
    db: str
    kategorien: int
    teile: int
    dateien: int
    dateien_nach_art: Dict[str, int]
    warnungen: List[IndexWarning]
    dauer_ms: int


class IndexStatus(BaseModel):
    vorhanden: bool
    db: str
    schema_version: Optional[int] = None
    aufgebaut_am: Optional[str] = None
    erzeugt_von: Optional[str] = None
    kategorien: Optional[int] = None
    teile: Optional[int] = None
    dateien: Optional[int] = None
    dateien_nach_art: Optional[Dict[str, int]] = None
