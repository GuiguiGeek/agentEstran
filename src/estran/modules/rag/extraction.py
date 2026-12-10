"""Extraction du texte et de la structure (étape 3.1, spécifications techniques 7.1).

Chaque format est ramené à du Markdown, que le découpeur sait couper par structure : texte,
Markdown, code et HTML ici ; PDF, Office et OpenDocument dans ``bureautique``.
:func:`extraire` est le point d'entrée unique du pipeline.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import ClassVar

#: Au-delà, un fichier est ignoré : un document plus long est presque toujours généré.
TAILLE_MAX_OCTETS = 2_000_000
#: Un PDF ou un document bureautique est souvent plus lourd, images comprises.
TAILLE_MAX_BUREAUTIQUE = 30_000_000


def decoder(contenu: bytes) -> str | None:
    """Texte UTF-8 (ou Latin-1 en secours) ; ``None`` pour un contenu binaire."""
    if b"\x00" in contenu[:8192]:
        return None
    try:
        return contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        texte = contenu.decode("latin-1")
        imprimables = sum(c.isprintable() or c in "\n\r\t" for c in texte[:8192])
        return texte if imprimables >= 0.95 * min(len(texte), 8192) else None


class _VersMarkdown(HTMLParser):
    IGNORES: ClassVar[set[str]] = {"script", "style", "noscript", "template", "svg", "head"}
    BLOCS: ClassVar[set[str]] = {
        "p", "div", "section", "article", "main", "header", "footer", "aside", "nav",
        "blockquote", "ul", "ol", "dl", "dt", "dd", "figure", "figcaption", "br", "hr",
    }  # fmt: skip

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sortie: list[str] = []
        self.ignore = 0
        self.pre = 0
        self.ligne_tableau: list[str] | None = None
        self.cellule: list[str] | None = None
        self.entetes_emis = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.IGNORES:
            self.ignore += 1
        elif self.ignore:
            return
        elif re.fullmatch(r"h[1-6]", tag):
            self.sortie.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "pre":
            self.pre += 1
            self.sortie.append("\n\n```\n")
        elif tag == "li":
            self.sortie.append("\n- ")
        elif tag == "table":
            self.sortie.append("\n\n")
            self.entetes_emis = False
        elif tag == "tr":
            self.ligne_tableau = []
        elif tag in {"td", "th"}:
            self.cellule = []
        elif tag in self.BLOCS:
            self.sortie.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.IGNORES:
            self.ignore = max(0, self.ignore - 1)
        elif self.ignore:
            return
        elif re.fullmatch(r"h[1-6]", tag):
            self.sortie.append("\n\n")
        elif tag == "pre":
            self.pre = max(0, self.pre - 1)
            self.sortie.append("\n```\n\n")
        elif tag in {"td", "th"} and self.cellule is not None and self.ligne_tableau is not None:
            self.ligne_tableau.append(" ".join("".join(self.cellule).split()).replace("|", "/"))
            self.cellule = None
        elif tag == "tr" and self.ligne_tableau is not None:
            self.sortie.append("| " + " | ".join(self.ligne_tableau) + " |\n")
            if not self.entetes_emis:
                self.sortie.append("|" + " --- |" * len(self.ligne_tableau) + "\n")
                self.entetes_emis = True
            self.ligne_tableau = None
        elif tag == "table":
            self.sortie.append("\n")
        elif tag in self.BLOCS:
            self.sortie.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self.ignore:
            return
        if self.cellule is not None:
            self.cellule.append(data)
        elif self.pre:
            self.sortie.append(data)
        else:
            self.sortie.append(re.sub(r"\s+", " ", data))


def extraire(contenu: bytes, type_document: str) -> tuple[str, str] | None:
    """Texte à découper et type à donner au découpeur ; ``None`` si le contenu est illisible.

    Un document bureautique devient du Markdown ; le reste est décodé tel quel (le découpeur
    sait traiter HTML, Markdown, code et texte).
    """
    from estran.modules.rag.bureautique import TYPES_BUREAUTIQUES, bureautique_vers_markdown

    if type_document in TYPES_BUREAUTIQUES:
        return bureautique_vers_markdown(contenu, type_document), "markdown"
    if type_document == "courriel":  # EF-RAG-02 : message RFC 5322
        from estran.modules.rag.connecteurs_email import courriel_vers_markdown

        return courriel_vers_markdown(contenu), "markdown"
    texte = decoder(contenu)
    return None if texte is None else (texte, type_document)


def html_vers_markdown(html: str) -> str:
    """HTML simplifié en Markdown : titres, paragraphes, listes, tableaux et blocs ``pre``."""
    analyseur = _VersMarkdown()
    analyseur.feed(html)
    analyseur.close()
    texte = "".join(analyseur.sortie)
    texte = re.sub(r"[ \t]+\n", "\n", texte)
    texte = re.sub(r"\n{3,}", "\n\n", texte)
    return texte.strip() + "\n"
