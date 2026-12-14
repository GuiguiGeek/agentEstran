"""Extraction PDF, Office et OpenDocument vers Markdown (EF-RAG-04)."""

from __future__ import annotations

import io
import zipfile

import pytest
from fabriques import docx, odp, ods, odt, pdf, pptx, xlsx

from estran.interfaces import ErreurPermanente
from estran.modules.rag import bureautique
from estran.modules.rag.bureautique import bureautique_vers_markdown
from estran.modules.rag.decoupage import DecoupeurStructure, type_document_pour
from estran.modules.rag.extraction import extraire


def test_docx() -> None:
    md = bureautique_vers_markdown(docx(), "docx")
    assert md.startswith("# Rapport Estran")
    assert "## Marées\n\nLa mer monte." in md
    assert "- Premier point" in md
    assert "| Nom | Rôle |\n| --- | --- |\n| Kerguelen | Pilote |" in md


def test_pptx_ordre_des_diapositives() -> None:
    md = bureautique_vers_markdown(pptx(), "pptx")
    assert md.index("Diapositive 1 : Ouverture") < md.index("Diapositive 2 : Bilan")
    assert md.index("Diapositive 2") < md.index("Diapositive 10 : Suite")
    assert "Bienvenue à Douarnenez." in md


def test_xlsx() -> None:
    md = bureautique_vers_markdown(xlsx(), "xlsx")
    assert md.startswith("## Budget")
    assert "| Agent | Coût |  |" in md and "| veilleur |  | 1.5 |" in md
    assert "|  | texte direct |  |" in md


def test_odt_odp_ods() -> None:
    texte = bureautique_vers_markdown(odt(), "odt")
    assert texte.startswith("# Journal")
    assert "Le superviseur relance\tles agents." in texte and "- Point un" in texte
    assert "| a | b |" in texte
    assert "## Diapositive 1 : Titre un" in bureautique_vers_markdown(odp(), "odp")
    # Les cellules et lignes vides répétées (un million de lignes) ne sont pas déroulées.
    feuille = bureautique_vers_markdown(ods(), "ods")
    assert feuille.strip() == "## Agents\n\n| nom |\n| --- |"


def test_pdf_une_section_par_page() -> None:
    md = bureautique_vers_markdown(pdf(["Bonjour Estran", "Seconde page"]), "pdf")
    assert "## Page 1\n\nBonjour Estran" in md and "## Page 2\n\nSeconde page" in md
    portions = DecoupeurStructure().decouper(md, "markdown")
    assert [p.titres for p in portions] == [["Page 1"], ["Page 2"]]


def test_documents_piege_ou_illisibles(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ErreurPermanente):
        bureautique_vers_markdown(b"pas un zip", "docx")
    with pytest.raises(ErreurPermanente):
        bureautique_vers_markdown(b"%PDF-1.4 tronque", "pdf")
    monkeypatch.setattr(bureautique, "DECOMPRESSE_MAX", 100)
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "0" * 10_000)
    with pytest.raises(ErreurPermanente, match="volumineux"):
        bureautique_vers_markdown(tampon.getvalue(), "docx")


def test_entite_externe_non_resolue(tmp_path: object) -> None:
    xml = (
        '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body></w:document>"
    )
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("word/document.xml", xml)
    try:
        md = bureautique_vers_markdown(tampon.getvalue(), "docx")
    except ErreurPermanente:
        return
    assert "root" not in md


def test_extraire_et_types() -> None:
    assert type_document_pour("rapport.PDF") == "pdf"
    assert type_document_pour("a/b.odt") == "odt"
    assert extraire(docx(), "docx") is not None
    assert extraire(docx(), "docx")[1] == "markdown"  # type: ignore[index]
    assert extraire("é".encode(), "texte") == ("é", "texte")
    assert extraire(b"\x00\x01", "texte") is None


def test_tableau_odf_borne_colonnes_et_repete_lignes_non_vides() -> None:
    import xml.etree.ElementTree as ET

    from estran.modules.rag.bureautique import COLONNES_MAX, _tableau_odf

    xml = (
        '<table:table xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        '<table:table-row table:number-rows-repeated="3">'
        '<table:table-cell table:number-columns-repeated="999999">'
        "<text:p>A</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )
    rendu = _tableau_odf(ET.fromstring(xml))
    lignes = [ligne for ligne in rendu.splitlines() if ligne.startswith("|")]
    # En-tête + séparateur + 2 lignes répétées restantes = 4 lignes (3 lignes de données).
    assert len(lignes) == 4
    assert lignes[0].count("A") == COLONNES_MAX
