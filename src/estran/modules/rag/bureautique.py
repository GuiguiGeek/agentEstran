"""Extraction des documents PDF et bureautiques vers Markdown (EF-RAG-04, spécifications 7.1).

- **PDF** : pypdf (Python pur, aucune bibliothèque système) ; une section « Page N » par page,
  pour que chaque portion dise d'où elle vient.
- **Office Open XML** (docx, pptx, xlsx) et **OpenDocument** (odt, odp, ods) : ce sont des
  archives ZIP de XML, lues avec la bibliothèque standard. Aucune dépendance lourde (lxml,
  Pillow), ce qui compte sur un Raspberry Pi. Titres, listes et tableaux sont conservés en
  Markdown ; une diapositive ou une feuille devient une section.

Garde-fous contre les fichiers piégés : taille décompressée plafonnée (bombe ZIP), et
``xml.etree`` ne résout pas les entités externes (XXE) ; expat 2.6 bloque l'expansion
exponentielle d'entités.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from xml.etree import ElementTree as ET

from estran.interfaces.erreurs import ErreurPermanente

#: Taille décompressée maximale lue dans une archive bureautique.
DECOMPRESSE_MAX = 50_000_000

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
DRAW = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"

TYPES_BUREAUTIQUES = frozenset({"pdf", "docx", "pptx", "xlsx", "odt", "odp", "ods"})


def _cellule(texte: str) -> str:
    return " ".join(texte.split()).replace("|", "/")


def _tableau(lignes: list[list[str]]) -> str:
    lignes = [ligne for ligne in lignes if any(c.strip() for c in ligne)]
    if not lignes:
        return ""
    largeur = max(len(ligne) for ligne in lignes)
    lignes = [ligne + [""] * (largeur - len(ligne)) for ligne in lignes]
    sortie = ["| " + " | ".join(_cellule(c) for c in lignes[0]) + " |",
              "|" + " --- |" * largeur]  # fmt: skip
    sortie += ["| " + " | ".join(_cellule(c) for c in ligne) + " |" for ligne in lignes[1:]]
    return "\n".join(sortie)


class _Archive:
    def __init__(self, contenu: bytes) -> None:
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(contenu))
        except zipfile.BadZipFile as erreur:
            raise ErreurPermanente("Archive bureautique illisible.") from erreur
        total = sum(info.file_size for info in self.zip.infolist())
        if total > DECOMPRESSE_MAX:
            raise ErreurPermanente(f"Document trop volumineux une fois décompressé ({total} o).")

    def noms(self) -> list[str]:
        return self.zip.namelist()

    def xml(self, nom: str) -> ET.Element | None:
        if nom not in self.zip.namelist():
            return None
        try:
            return ET.fromstring(self.zip.read(nom))
        except ET.ParseError as erreur:
            raise ErreurPermanente(f"XML invalide dans {nom}.") from erreur


# Office Open XML


def _texte_w(element: ET.Element) -> str:
    morceaux = []
    for noeud in element.iter():
        if noeud.tag == W + "t" and noeud.text:
            morceaux.append(noeud.text)
        elif noeud.tag == W + "tab":
            morceaux.append("\t")
        elif noeud.tag in (W + "br", W + "cr"):
            morceaux.append("\n")
    return "".join(morceaux)


def _niveau_titre(paragraphe: ET.Element) -> int | None:
    style = paragraphe.find(f"{W}pPr/{W}pStyle")
    if style is None:
        return None
    valeur = style.get(W + "val", "")
    if valeur.lower() == "title":
        return 1
    trouve = re.search(r"(?:heading|titre)\s*(\d)", valeur, re.IGNORECASE)
    return min(6, int(trouve.group(1))) if trouve else None


def docx_vers_markdown(contenu: bytes) -> str:
    archive = _Archive(contenu)
    racine = archive.xml("word/document.xml")
    if racine is None:
        raise ErreurPermanente("Document Word sans word/document.xml.")
    corps = racine.find(W + "body")
    blocs: list[str] = []
    for element in corps if corps is not None else []:
        if element.tag == W + "p":
            texte = _texte_w(element).strip()
            if not texte:
                continue
            niveau = _niveau_titre(element)
            liste = element.find(f"{W}pPr/{W}numPr") is not None
            blocs.append(("#" * niveau + " " if niveau else "- " if liste else "") + texte)
        elif element.tag == W + "tbl":
            lignes = [
                [_texte_w(cellule) for cellule in ligne.findall(W + "tc")]
                for ligne in element.findall(W + "tr")
            ]
            blocs.append(_tableau(lignes))
    return "\n\n".join(b for b in blocs if b) + "\n"


def _numero(nom: str) -> int:
    trouve = re.search(r"(\d+)\.xml$", nom)
    return int(trouve.group(1)) if trouve else 0


def pptx_vers_markdown(contenu: bytes) -> str:
    archive = _Archive(contenu)
    diapositives = sorted(
        (n for n in archive.noms() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_numero
    )
    sections = []
    for nom in diapositives:
        racine = archive.xml(nom)
        if racine is None:
            continue
        paragraphes = []
        for p in racine.iter(A + "p"):
            texte = "".join(t.text or "" for t in p.iter(A + "t")).strip()
            if texte:
                paragraphes.append(texte)
        titre = paragraphes[0] if paragraphes else ""
        entete = f"## Diapositive {_numero(nom)}" + (f" : {titre}" if titre else "")
        sections.append("\n\n".join([entete, *paragraphes[1:]]))
    return "\n\n".join(sections) + "\n"


def _colonne(reference: str) -> int:
    lettres = re.match(r"[A-Z]+", reference or "A")
    valeur = 0
    for lettre in lettres.group(0) if lettres else "A":
        valeur = valeur * 26 + ord(lettre) - 64
    return valeur - 1


def xlsx_vers_markdown(contenu: bytes, lignes_max: int = 2000) -> str:
    archive = _Archive(contenu)
    partages: list[str] = []
    racine_partages = archive.xml("xl/sharedStrings.xml")
    if racine_partages is not None:
        for si in racine_partages.findall(S + "si"):
            partages.append("".join(t.text or "" for t in si.iter(S + "t")))
    classeur = archive.xml("xl/workbook.xml")
    noms_feuilles = (
        [f.get("name", "") for f in classeur.iter(S + "sheet")] if classeur is not None else []
    )
    feuilles = sorted(
        (n for n in archive.noms() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
        key=_numero,
    )
    sections = []
    for index, nom in enumerate(feuilles):
        racine = archive.xml(nom)
        if racine is None:
            continue
        lignes: list[list[str]] = []
        for ligne in racine.iter(S + "row"):
            valeurs: dict[int, str] = {}
            for cellule in ligne.findall(S + "c"):
                type_cellule = cellule.get("t")
                v = cellule.find(S + "v")
                if type_cellule == "s" and v is not None and v.text:
                    texte = partages[int(v.text)] if int(v.text) < len(partages) else ""
                elif type_cellule == "inlineStr":
                    texte = "".join(t.text or "" for t in cellule.iter(S + "t"))
                else:
                    texte = v.text if v is not None and v.text else ""
                valeurs[_colonne(cellule.get("r", ""))] = texte
            if valeurs:
                lignes.append([valeurs.get(i, "") for i in range(max(valeurs) + 1)])
            if len(lignes) >= lignes_max:
                break
        titre = noms_feuilles[index] if index < len(noms_feuilles) else f"Feuille {index + 1}"
        tableau = _tableau(lignes)
        if tableau:
            sections.append(f"## {titre}\n\n{tableau}")
    return "\n\n".join(sections) + "\n"


# OpenDocument


def _texte_odf(element: ET.Element) -> str:
    morceaux: list[str] = []

    def parcourir(noeud: ET.Element) -> None:
        if noeud.text:
            morceaux.append(noeud.text)
        for enfant in noeud:
            if enfant.tag == TEXT + "s":
                morceaux.append(" " * int(enfant.get(TEXT + "c", "1")))
            elif enfant.tag == TEXT + "tab":
                morceaux.append("\t")
            elif enfant.tag == TEXT + "line-break":
                morceaux.append("\n")
            else:
                parcourir(enfant)
            if enfant.tail:
                morceaux.append(enfant.tail)

    parcourir(element)
    return "".join(morceaux)


def _blocs_odf(element: ET.Element) -> Iterator[str]:
    for enfant in element:
        if enfant.tag == TEXT + "h":
            niveau = min(6, int(enfant.get(TEXT + "outline-level", "1")))
            texte = _texte_odf(enfant).strip()
            if texte:
                yield "#" * niveau + " " + texte
        elif enfant.tag == TEXT + "p":
            texte = _texte_odf(enfant).strip()
            if texte:
                yield texte
        elif enfant.tag == TEXT + "list":
            for p in enfant.iter(TEXT + "p"):
                texte = _texte_odf(p).strip()
                if texte:
                    yield "- " + texte
        elif enfant.tag == TABLE + "table":
            yield _tableau_odf(enfant)
        elif enfant.tag in (TEXT + "section", OFFICE + "text"):
            yield from _blocs_odf(enfant)


COLONNES_MAX = 200


def _tableau_odf(
    table: ET.Element, lignes_max: int = 2000, colonnes_max: int = COLONNES_MAX
) -> str:
    lignes: list[list[str]] = []
    for ligne in table.iter(TABLE + "table-row"):
        cellules: list[str] = []
        for cellule in ligne:
            if cellule.tag not in (TABLE + "table-cell", TABLE + "covered-table-cell"):
                continue
            restantes = colonnes_max - len(cellules)
            if restantes <= 0:
                break
            texte = "\n".join(_texte_odf(p) for p in cellule.iter(TEXT + "p"))
            # Les cellules vides répétées (jusqu'à la fin de la feuille) sont ignorées,
            # et les cellules non vides répétées sont bornées (anti-OOM).
            fois = max(1, int(cellule.get(TABLE + "number-columns-repeated", "1")))
            nb = min(fois, restantes) if texte else min(fois, 1, restantes)
            cellules.extend([texte] * nb)
        while cellules and not cellules[-1].strip():
            cellules.pop()
        rep_brute = max(1, int(ligne.get(TABLE + "number-rows-repeated", "1")))
        repetition = min(rep_brute, max(0, lignes_max - len(lignes))) if cellules else 1
        lignes.extend([cellules] * repetition)
        if len(lignes) >= lignes_max:
            break
    return _tableau(lignes)


def odf_vers_markdown(contenu: bytes, type_document: str) -> str:
    archive = _Archive(contenu)
    racine = archive.xml("content.xml")
    if racine is None:
        raise ErreurPermanente("Document OpenDocument sans content.xml.")
    corps = racine.find(OFFICE + "body")
    if corps is None:
        return ""
    if type_document == "odt":
        texte = corps.find(OFFICE + "text")
        return "\n\n".join(_blocs_odf(texte)) + "\n" if texte is not None else ""
    sections = []
    if type_document == "odp":
        for numero, page in enumerate(corps.iter(DRAW + "page"), start=1):
            paragraphes = [t for t in (_texte_odf(p).strip() for p in page.iter(TEXT + "p")) if t]
            titre = page.get(DRAW + "name", "")
            entete = f"## Diapositive {numero}" + (
                f" : {paragraphes[0]}" if paragraphes else f" : {titre}" if titre else ""
            )
            sections.append("\n\n".join([entete, *paragraphes[1:]]))
    else:
        for table in corps.iter(TABLE + "table"):
            tableau = _tableau_odf(table)
            if tableau:
                sections.append(f"## {table.get(TABLE + 'name', 'Feuille')}\n\n{tableau}")
    return "\n\n".join(sections) + "\n"


# PDF


def pdf_vers_markdown(contenu: bytes, pages_max: int = 2000) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        lecteur = PdfReader(io.BytesIO(contenu))
        if lecteur.is_encrypted:
            raise ErreurPermanente("PDF chiffré : non indexé.")
        sections = []
        for numero, page in enumerate(lecteur.pages[:pages_max], start=1):
            texte = (page.extract_text() or "").strip()
            if texte:
                # Les lignes coupées en fin de page sont recollées en paragraphes.
                texte = re.sub(r"(?<![.!?:;])\n(?=[a-zà-ÿ])", " ", texte)
                sections.append(f"## Page {numero}\n\n{texte}")
    except PdfReadError as erreur:
        raise ErreurPermanente(f"PDF illisible : {erreur}") from erreur
    return "\n\n".join(sections) + "\n"


def bureautique_vers_markdown(contenu: bytes, type_document: str) -> str:
    """Texte Markdown d'un PDF ou d'un document bureautique."""
    match type_document:
        case "pdf":
            return pdf_vers_markdown(contenu)
        case "docx":
            return docx_vers_markdown(contenu)
        case "pptx":
            return pptx_vers_markdown(contenu)
        case "xlsx":
            return xlsx_vers_markdown(contenu)
        case "odt" | "odp" | "ods":
            return odf_vers_markdown(contenu, type_document)
    raise ErreurPermanente(f"Type bureautique inconnu : {type_document}")
