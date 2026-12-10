"""Découpage des documents par structure (étape 3.1, EF-RAG-04, spécifications techniques 7.1).

Règles :

- un titre ouvre une portion, et chaque portion garde le chemin de titres qui la contient ;
- les blocs (paragraphes, listes) s'ajoutent jusqu'à la taille cible (400 tokens par défaut) ;
  quand une section déborde, la portion suivante reprend la fin de la précédente
  (recouvrement de 50 tokens par défaut) ;
- un tableau ou un bloc de code n'est jamais coupé au milieu, quitte à dépasser la cible ;
- pour le code, une fonction ou une classe par portion (une classe trop longue est découpée
  par méthode, le nom de la classe allant dans les titres).

Les tokens sont estimés (1 token pour 4 caractères) : le découpage doit tourner sans modèle,
sur un Raspberry Pi, et quelques pour cent d'écart sur la taille cible sont sans effet.
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import ClassVar

from estran.interfaces.types import Portion
from estran.modules.rag.extraction import html_vers_markdown

TAILLE_CIBLE = 400
RECOUVREMENT = 50
CARACTERES_PAR_TOKEN = 4

#: Types de document reconnus par extension (en minuscules, avec le point).
EXTENSIONS: dict[str, str] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "texte",
    ".txt": "texte",
    ".html": "html",
    ".htm": "html",
    ".eml": "courriel",
    ".py": "python",
    ".pyi": "python",
    **{
        ext: "code"
        for ext in (
            ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".rs", ".go", ".java", ".kt",
            ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".swift", ".rb", ".php", ".sh",
            ".ps1", ".lua", ".sql", ".vue", ".svelte", ".scala", ".dart",
        )
    },
    **{ext: ext[1:] for ext in (".pdf", ".docx", ".pptx", ".xlsx", ".odt", ".odp", ".ods")},
    **{ext: "texte" for ext in (".yaml", ".yml", ".toml", ".json", ".ini", ".cfg", ".csv")},
}  # fmt: skip

_TITRE_MD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_CLOTURE = re.compile(r"^\s*(`{3,}|~{3,})")
_LIGNE_TABLEAU = re.compile(r"^\s*\|")
_FIN_PHRASE = re.compile(r"(?<=[.!?…:;])\s+")


def estimer_tokens(texte: str) -> int:
    """Estimation sans tokenizer : 1 token pour 4 caractères, au moins 1 si non vide."""
    return 0 if not texte else max(1, -(-len(texte) // CARACTERES_PAR_TOKEN))


def empreinte(texte: str) -> str:
    """Empreinte SHA-256 du texte d'une portion : une portion inchangée n'est pas retraitée."""
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def type_document_pour(chemin: str) -> str | None:
    """Type de document d'après l'extension ; ``None`` si le fichier n'est pas pris en charge."""
    nom = PurePosixPath(chemin.replace("\\", "/")).name.lower()
    if nom in {"readme", "license", "licence", "changelog", "notice", "authors"}:
        return "texte"
    return EXTENSIONS.get(PurePosixPath(nom).suffix)


def identifiant_portion(source: str, chemin: str, position: int) -> str:
    """Identifiant stable : même source, même chemin, même position, même identifiant.

    Une portion modifiée garde donc son identifiant et voit seulement son empreinte changer,
    ce qui permet de remplacer ses entrées dans les index au lieu d'en ajouter.
    """
    base = hashlib.sha256(f"{source}\0{chemin}".encode()).hexdigest()[:20]
    return f"{base}-{position:05d}"


@dataclass(frozen=True)
class Bloc:
    """Unité insécable ou divisible d'un document, avant regroupement en portions."""

    texte: str
    titres: tuple[str, ...]
    insecable: bool = False
    ouvre_section: bool = False


@dataclass
class DecoupeurStructure:
    """Implémentation par défaut du contrat ``Decoupeur`` (Markdown, texte, HTML, code)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Decoupeur": "0.2.0"}

    taille_cible: int = TAILLE_CIBLE
    recouvrement: int = RECOUVREMENT
    _types: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.taille_cible < 20:
            raise ValueError("La taille cible doit valoir au moins 20 tokens.")
        if not 0 <= self.recouvrement < self.taille_cible // 2:
            raise ValueError("Le recouvrement doit être positif et inférieur à la demi-cible.")

    def decouper(
        self, document: str, type_document: str, source: str = "", chemin: str = ""
    ) -> list[Portion]:
        document = document.replace("\r\n", "\n").replace("\r", "\n")
        if not document.strip():
            return []
        blocs = self._blocs(document, type_document)
        textes = list(self._regrouper(blocs))
        return [
            Portion(
                id=identifiant_portion(source, chemin, position),
                source=source,
                chemin=chemin,
                position=position,
                texte=texte,
                titres=list(titres),
                empreinte=empreinte(texte),
            )
            for position, (texte, titres) in enumerate(textes)
        ]

    # Extraction des blocs selon le type

    def _blocs(self, document: str, type_document: str) -> list[Bloc]:
        match type_document:
            case "markdown":
                return list(_blocs_markdown(document))
            case "html":
                return list(_blocs_markdown(html_vers_markdown(document)))
            case "python":
                try:
                    return list(self._blocs_python(document))
                except SyntaxError:
                    return list(_blocs_code(document))
            case "code":
                return list(_blocs_code(document))
            case _:
                return list(_blocs_texte(document, ()))

    def _blocs_python(self, document: str) -> Iterator[Bloc]:
        arbre = ast.parse(document)
        lignes = document.split("\n")
        curseur = 0  # première ligne (index 0) non encore émise
        for noeud in arbre.body:
            if not isinstance(noeud, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            debut = _debut_avec_decorateurs(noeud) - 1
            fin = noeud.end_lineno or noeud.lineno
            entre = "\n".join(lignes[curseur:debut]).strip()
            if entre:
                yield from _blocs_texte(entre, (), insecable_si_court=True)
            texte = "\n".join(lignes[debut:fin]).rstrip()
            if (
                isinstance(noeud, ast.ClassDef)
                and estimer_tokens(texte) > self.taille_cible
                and any(isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) for n in noeud.body)
            ):
                yield from _blocs_classe(noeud, lignes)
            else:
                yield Bloc(texte, (noeud.name,), insecable=True, ouvre_section=True)
            curseur = fin
        reste = "\n".join(lignes[curseur:]).strip()
        if reste:
            yield from _blocs_texte(reste, (), insecable_si_court=True)

    # Regroupement des blocs en portions

    def _regrouper(self, blocs: list[Bloc]) -> Iterator[tuple[str, tuple[str, ...]]]:
        courant: list[str] = []
        titres: tuple[str, ...] = ()
        taille = 0
        dernier_divisible = ""

        def vider() -> Iterator[tuple[str, tuple[str, ...]]]:
            texte = "\n\n".join(courant).strip()
            if texte:
                yield texte, titres

        for bloc in blocs:
            for morceau in self._fragmenter(bloc):
                tokens = estimer_tokens(morceau)
                nouvelle_section = bloc.ouvre_section or bloc.titres != titres
                if courant and (nouvelle_section or taille + tokens > self.taille_cible):
                    yield from vider()
                    courant, taille = [], 0
                    # Recouvrement : seulement à l'intérieur d'une même section de prose.
                    if not nouvelle_section and dernier_divisible and not bloc.insecable:
                        reprise = _fin(dernier_divisible, self.recouvrement)
                        courant, taille = [reprise], estimer_tokens(reprise)
                titres = bloc.titres
                courant.append(morceau)
                taille += tokens
                dernier_divisible = "" if bloc.insecable else morceau
        yield from vider()

    def _fragmenter(self, bloc: Bloc) -> Iterator[str]:
        """Un bloc insécable reste entier ; un bloc de prose trop long est coupé par phrases."""
        if bloc.insecable or estimer_tokens(bloc.texte) <= self.taille_cible:
            yield bloc.texte
            return
        morceau: list[str] = []
        taille = 0
        for phrase in _phrases(bloc.texte, self.taille_cible):
            t = estimer_tokens(phrase) + 1
            if morceau and taille + t > self.taille_cible:
                yield " ".join(morceau)
                morceau, taille = [], 0
            morceau.append(phrase)
            taille += t
        if morceau:
            yield " ".join(morceau)


def _phrases(texte: str, taille_max: int) -> Iterator[str]:
    """Phrases du texte ; une « phrase » plus longue que la cible est coupée par mots."""
    for phrase in _FIN_PHRASE.split(texte):
        if estimer_tokens(phrase) <= taille_max:
            yield phrase
            continue
        mots = phrase.split()
        morceau: list[str] = []
        for mot in mots:
            if morceau and estimer_tokens(" ".join([*morceau, mot])) > taille_max:
                yield " ".join(morceau)
                morceau = []
            morceau.append(mot)
        if morceau:
            yield " ".join(morceau)


def _fin(texte: str, tokens: int) -> str:
    """Les derniers mots de ``texte`` qui tiennent dans ``tokens`` tokens (recouvrement)."""
    if tokens <= 0:
        return ""
    mots = texte.split()
    garde: list[str] = []
    for mot in reversed(mots):
        if estimer_tokens(" ".join([mot, *garde])) > tokens:
            break
        garde.insert(0, mot)
    return " ".join(garde)


def _blocs_markdown(document: str) -> Iterator[Bloc]:
    pile: list[tuple[int, str]] = []
    lignes = document.split("\n")
    i = 0
    paragraphe: list[str] = []
    ouvre = False

    def titres() -> tuple[str, ...]:
        return tuple(t for _, t in pile)

    def vider() -> Iterator[Bloc]:
        nonlocal paragraphe, ouvre
        texte = "\n".join(paragraphe).strip()
        if texte:
            yield Bloc(texte, titres(), ouvre_section=ouvre)
            ouvre = False
        paragraphe = []

    while i < len(lignes):
        ligne = lignes[i]
        if cloture := _CLOTURE.match(ligne):
            yield from vider()
            marque = cloture.group(1)
            j = i + 1
            while j < len(lignes) and not lignes[j].strip().startswith(marque):
                j += 1
            yield Bloc(
                "\n".join(lignes[i : j + 1]).strip(), titres(), insecable=True, ouvre_section=ouvre
            )
            ouvre = False
            i = j + 1
            continue
        if _LIGNE_TABLEAU.match(ligne):
            yield from vider()
            j = i
            while j < len(lignes) and _LIGNE_TABLEAU.match(lignes[j]):
                j += 1
            yield Bloc(
                "\n".join(lignes[i:j]).strip(), titres(), insecable=True, ouvre_section=ouvre
            )
            ouvre = False
            i = j
            continue
        if titre := _TITRE_MD.match(ligne):
            yield from vider()
            niveau = len(titre.group(1))
            while pile and pile[-1][0] >= niveau:
                pile.pop()
            pile.append((niveau, titre.group(2)))
            ouvre = True
            paragraphe = [ligne]
            i += 1
            continue
        if not ligne.strip():
            if paragraphe and not (len(paragraphe) == 1 and _TITRE_MD.match(paragraphe[0])):
                yield from vider()
        else:
            paragraphe.append(ligne)
        i += 1
    yield from vider()


def _blocs_texte(
    document: str, titres: tuple[str, ...], *, insecable_si_court: bool = False
) -> Iterator[Bloc]:
    for paragraphe in re.split(r"\n\s*\n", document):
        texte = paragraphe.strip()
        if texte:
            yield Bloc(texte, titres, insecable=insecable_si_court and "\n" in texte)


def _blocs_code(document: str) -> Iterator[Bloc]:
    """Code non Python : blocs séparés par une ligne vide au premier niveau d'accolades.

    Une définition (fonction, classe, struct…) commence en colonne 0 après une ligne vide dans
    la plupart des langages : couper là garde une définition par bloc sans analyseur dédié.
    """
    lignes = document.split("\n")
    profondeur = 0
    courant: list[str] = []
    for ligne in lignes:
        if not ligne.strip() and profondeur <= 0 and courant:
            yield Bloc("\n".join(courant).strip("\n"), (), insecable=True, ouvre_section=True)
            courant = []
            profondeur = 0
            continue
        if ligne.strip() or courant:
            courant.append(ligne)
        sans_chaines = re.sub(r"(\"(\\.|[^\"\\])*\"|'(\\.|[^'\\])*')", "", ligne)
        profondeur += sans_chaines.count("{") - sans_chaines.count("}")
    if any(ligne.strip() for ligne in courant):
        yield Bloc("\n".join(courant).strip("\n"), (), insecable=True, ouvre_section=True)


def _debut_avec_decorateurs(noeud: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
    return min([noeud.lineno, *(d.lineno for d in noeud.decorator_list)])


def _blocs_classe(noeud: ast.ClassDef, lignes: list[str]) -> Iterator[Bloc]:
    """Classe trop longue : son en-tête, puis une portion par méthode."""
    titres = (noeud.name,)
    curseur = _debut_avec_decorateurs(noeud) - 1
    for enfant in noeud.body:
        if not isinstance(enfant, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        debut = _debut_avec_decorateurs(enfant) - 1
        entre = "\n".join(lignes[curseur:debut]).strip("\n")
        if entre.strip():
            yield Bloc(entre, titres, insecable=True, ouvre_section=True)
        fin = enfant.end_lineno or enfant.lineno
        yield Bloc(
            "\n".join(lignes[debut:fin]).strip("\n"),
            (*titres, enfant.name),
            insecable=True,
            ouvre_section=True,
        )
        curseur = fin
    fin_classe = noeud.end_lineno or noeud.lineno
    reste = "\n".join(lignes[curseur:fin_classe]).strip("\n")
    if reste.strip():
        yield Bloc(reste, titres, insecable=True, ouvre_section=True)
