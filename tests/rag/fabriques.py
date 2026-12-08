"""Petits documents PDF, Office et OpenDocument fabriqués à la volée pour les tests."""

from __future__ import annotations

import io
import zipfile

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
ODF = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"'
)


def document_odf(nature: str, corps: str) -> bytes:
    contenu = (
        f"<office:document-content {ODF}><office:body><office:{nature}>{corps}"
        f"</office:{nature}></office:body></office:document-content>"
    )
    return archive({"content.xml": contenu})


def archive(fichiers: dict[str, str]) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in fichiers.items():
            z.writestr(nom, contenu)
    return tampon.getvalue()


def docx() -> bytes:
    def p(texte: str, style: str | None = None, liste: bool = False) -> str:
        proprietes = ""
        if style or liste:
            proprietes = "<w:pPr>"
            proprietes += f'<w:pStyle w:val="{style}"/>' if style else ""
            proprietes += '<w:numPr><w:numId w:val="1"/></w:numPr>' if liste else ""
            proprietes += "</w:pPr>"
        return f"<w:p>{proprietes}<w:r><w:t>{texte}</w:t></w:r></w:p>"

    cellule = "<w:tc>{}</w:tc>"
    tableau = (
        "<w:tbl><w:tr>" + cellule.format(p("Nom")) + cellule.format(p("Rôle")) + "</w:tr>"
        "<w:tr>" + cellule.format(p("Kerguelen")) + cellule.format(p("Pilote")) + "</w:tr></w:tbl>"
    )
    corps = (
        p("Rapport Estran", "Title") + p("Marées", "Heading2") + p("La mer monte.")
        + p("Premier point", liste=True) + tableau
    )  # fmt: skip
    return archive({"word/document.xml": f"<w:document {W}><w:body>{corps}</w:body></w:document>"})


def pptx() -> bytes:
    def diapo(*textes: str) -> str:
        paragraphes = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in textes)
        forme = f"<p:sp><p:txBody>{paragraphes}</p:txBody></p:sp>"
        return f"<p:sld {P} {A}><p:cSld><p:spTree>{forme}</p:spTree></p:cSld></p:sld>"

    return archive({
        "ppt/slides/slide2.xml": diapo("Bilan", "Tout va bien."),
        "ppt/slides/slide10.xml": diapo("Suite", "Lot 4."),
        "ppt/slides/slide1.xml": diapo("Ouverture", "Bienvenue à Douarnenez."),
    })  # fmt: skip


def xlsx() -> bytes:
    partages = f"<sst {S}><si><t>Agent</t></si><si><t>Coût</t></si><si><t>veilleur</t></si></sst>"
    feuille = (
        f"<worksheet {S}><sheetData>"
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="C2"><v>1.5</v></c></row>'
        '<row r="3"><c r="B3" t="inlineStr"><is><t>texte direct</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    classeur = f'<workbook {S}><sheets><sheet name="Budget" sheetId="1"/></sheets></workbook>'
    return archive({
        "xl/sharedStrings.xml": partages, "xl/worksheets/sheet1.xml": feuille,
        "xl/workbook.xml": classeur,
    })  # fmt: skip


def odt() -> bytes:
    corps = (
        '<text:h text:outline-level="1">Journal</text:h>'
        "<text:p>Le superviseur<text:s/>relance<text:tab/>les agents.</text:p>"
        "<text:list><text:list-item><text:p>Point un</text:p></text:list-item></text:list>"
        '<table:table table:name="T"><table:table-row><table:table-cell><text:p>a</text:p>'
        "</table:table-cell><table:table-cell><text:p>b</text:p></table:table-cell>"
        "</table:table-row></table:table>"
    )
    return document_odf("text", corps)


def ods() -> bytes:
    feuille = (
        '<table:table table:name="Agents"><table:table-row>'
        "<table:table-cell><text:p>nom</text:p></table:table-cell>"
        '<table:table-cell table:number-columns-repeated="1000"/></table:table-row>'
        '<table:table-row table:number-rows-repeated="1048000">'
        "<table:table-cell/></table:table-row>"
        "</table:table>"
    )
    return document_odf("spreadsheet", feuille)


def odp() -> bytes:
    pages = (
        '<draw:page draw:name="p1"><draw:frame><draw:text-box><text:p>Titre un</text:p>'
        "<text:p>Contenu</text:p></draw:text-box></draw:frame></draw:page>"
    )
    return document_odf("presentation", pages)


def pdf(pages: list[str]) -> bytes:
    """PDF minimal, une ligne de texte Helvetica par page, avec table xref exacte."""
    objets: list[bytes] = []
    n = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objets.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objets.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    police = 3 + 2 * n
    for i, texte in enumerate(pages):
        objets.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {police} 0 R >> >> >>".encode()
        )
        flux = f"BT /F1 12 Tf 72 720 Td ({texte}) Tj ET".encode("latin-1")
        objets.append(b"<< /Length %d >>\nstream\n" % len(flux) + flux + b"\nendstream")
    objets.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    sortie = io.BytesIO()
    sortie.write(b"%PDF-1.4\n")
    positions = []
    for numero, objet in enumerate(objets, start=1):
        positions.append(sortie.tell())
        sortie.write(f"{numero} 0 obj\n".encode() + objet + b"\nendobj\n")
    xref = sortie.tell()
    sortie.write(f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode())
    for position in positions:
        sortie.write(f"{position:010d} 00000 n \n".encode())
    sortie.write(
        f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return sortie.getvalue()
