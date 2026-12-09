"""Compétences : procédures réutilisables chargées à la demande (étape 2.6, EF-CMPT, ADR 0030).

Une compétence est un fichier Markdown (EF-CMPT-01) ::

    ---
    nom: publier-une-version
    description: Quand publier une version d'Estran : étiquette, notes et vérifications.
    ---
    # Publier une version

    ## Étapes
    1. …

    ## Règles
    - …

    ## Exemples
    …

- :func:`lire_competence` valide ce format (en-tête YAML, nom, description, sections
  Étapes, Règles et Exemples) ; :func:`lire_proposition` est la version tolérante pour un
  texte écrit par le curateur.
- :class:`CatalogueCompetences` rend le bloc des **descriptions** ajouté aux consignes, donc
  au préfixe stable de chaque boucle (EF-CMPT-02) : trié par nom, il ne change que lorsque
  les compétences changent, ce qui préserve le cache de prompt.
- :class:`OutilCompetence` est l'outil ``competence`` du modèle : il charge le contenu
  complet d'une compétence. Son résultat commence par ``<competence`` : la compaction ne le
  retire ni ne le résume jamais (EF-CMP-07, « compétences chargées »).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

import yaml

from estran.core.evenements import signaler
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.stockage import Competences
from estran.interfaces.types import Competence, StatutCompetence

__all__ = [
    "BALISE_COMPETENCE",
    "SECTIONS_OBLIGATOIRES",
    "CatalogueCompetences",
    "FichierCompetence",
    "OutilCompetence",
    "lire_competence",
    "lire_proposition",
    "normaliser_nom",
    "rendre_competence",
    "resumer",
    "visible",
]

#: Début du résultat de l'outil ``competence`` : la compaction épingle ces résultats.
BALISE_COMPETENCE = "<competence "

#: Sections exigées par EF-CMPT-01, comparées sans accents ni casse (singulier accepté).
SECTIONS_OBLIGATOIRES = ("etapes", "regles", "exemples")

NOM_MAX = 64
DESCRIPTION_MAX = 300

_MOTIF_ENTETE = re.compile(r"\A\s*---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_MOTIF_TITRE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)


def _sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def normaliser_nom(texte: str) -> str:
    """Nom de compétence : minuscules sans accents, mots séparés par des tirets."""
    simple = re.sub(r"[^a-z0-9]+", "-", _sans_accents(texte).lower()).strip("-")
    return simple[:NOM_MAX].rstrip("-")


def _cle_section(titre: str) -> str:
    cle = re.sub(r"[^a-z ]+", "", _sans_accents(titre).lower()).strip()
    cle = cle.split(" ")[0] if cle else ""
    return cle if cle.endswith("s") else cle + "s"


@dataclass(frozen=True)
class FichierCompetence:
    """Compétence lue depuis son Markdown."""

    nom: str
    description: str
    #: Le fichier complet, normalisé (en-tête réécrit, fins de ligne LF).
    contenu: str


def _entete_et_corps(texte: str) -> tuple[dict[str, Any], str]:
    trouve = _MOTIF_ENTETE.match(texte)
    if not trouve:
        return {}, texte
    try:
        entete = yaml.safe_load(trouve.group(1)) or {}
    except yaml.YAMLError as exc:
        raise ErreurPermanente(f"En-tête YAML de la compétence illisible : {exc}") from exc
    if not isinstance(entete, dict):
        raise ErreurPermanente("L'en-tête de la compétence doit être un dictionnaire YAML.")
    return entete, texte[trouve.end() :]


def _sections(corps: str) -> set[str]:
    return {_cle_section(m.group(2)) for m in _MOTIF_TITRE.finditer(corps)}


def rendre_competence(nom: str, description: str, corps: str) -> str:
    """Markdown canonique : en-tête YAML (nom, description) puis corps, fins de ligne LF."""
    entete = yaml.safe_dump(
        {"nom": nom, "description": description},
        allow_unicode=True, sort_keys=False, width=10_000,
    ).strip()  # fmt: skip
    corps = corps.replace("\r\n", "\n").strip("\n")
    return f"---\n{entete}\n---\n\n{corps}\n"


def lire_competence(texte: str, nom: str | None = None) -> FichierCompetence:
    """Valide une compétence (EF-CMPT-01) ; ``nom`` remplace celui de l'en-tête s'il est donné.

    Lève :class:`ErreurPermanente` avec la liste des problèmes : en-tête, nom ou description
    manquants, description trop longue, section Étapes, Règles ou Exemples absente.
    """
    texte = texte.replace("\r\n", "\n")
    entete, corps = _entete_et_corps(texte)
    problemes: list[str] = []
    if not entete:
        problemes.append("en-tête YAML (--- nom, description ---) absent")
    brut = nom or str(entete.get("nom") or "")
    nom_final = normaliser_nom(brut)
    if not nom_final:
        problemes.append("nom absent")
    description = " ".join(str(entete.get("description") or "").split())
    if not description:
        problemes.append("description absente")
    elif len(description) > DESCRIPTION_MAX:
        problemes.append(f"description de plus de {DESCRIPTION_MAX} caractères")
    manquantes = [s for s in SECTIONS_OBLIGATOIRES if s not in _sections(corps)]
    if manquantes:
        problemes.append("section(s) absente(s) : " + ", ".join(manquantes))
    if problemes:
        raise ErreurPermanente("Compétence invalide : " + " ; ".join(problemes) + ".")
    return FichierCompetence(
        nom_final, description, rendre_competence(nom_final, description, corps)
    )


def lire_proposition(texte: str, justification: str = "") -> FichierCompetence:
    """Compétence proposée par le curateur, lue avec tolérance.

    Sans en-tête, le nom vient du premier titre et la description de la justification (ou du
    premier paragraphe). Les sections restent obligatoires : une proposition sans étapes,
    règles ni exemples n'est pas une compétence.
    """
    texte = texte.replace("\r\n", "\n").strip()
    entete, corps = _entete_et_corps(texte)
    titre = _MOTIF_TITRE.search(corps)
    nom = str(entete.get("nom") or (titre.group(2) if titre else "") or "")
    description = str(entete.get("description") or justification or "").strip()
    if not description:
        paragraphe = next(
            (p for p in corps.split("\n\n") if p.strip() and not p.lstrip().startswith("#")),
            "",
        )
        description = paragraphe.strip()
    description = " ".join(description.split())
    if len(description) > DESCRIPTION_MAX:
        description = description[: DESCRIPTION_MAX - 1].rstrip() + "…"
    return lire_competence(rendre_competence(normaliser_nom(nom), description, corps))


def _estimer(texte: str) -> int:
    return math.ceil(len(texte) / 3.5)


ENTETE_CATALOGUE = (
    "Compétences disponibles : avant une tâche qui correspond à l'une d'elles, charge-la avec "
    "l'outil competence et suis ses étapes et ses règles."
)


class CatalogueCompetences:
    """Bloc des descriptions de compétences, ajouté aux consignes (EF-CMPT-02).

    S'utilise comme ``competences`` de la boucle : ``await catalogue()`` rend le bloc, ou
    ``None`` s'il n'y a aucune compétence. Un budget de tokens borne le bloc ; au-delà, les
    compétences suivantes (par ordre de nom) sont omises et l'événement le signale.
    """

    def __init__(
        self,
        magasin: Competences,
        agent: str,
        *,
        budget_tokens: int = 1500,
        compter: Callable[[str], int] = _estimer,
    ) -> None:
        self._magasin = magasin
        self._agent = agent
        self._budget = budget_tokens
        self._compter = compter

    async def __call__(self) -> str | None:
        if self._budget <= 0:
            return None
        visibles = await self._magasin.lister(self._agent)
        if not visibles:
            return None
        lignes = [ENTETE_CATALOGUE]
        utilise = self._compter(lignes[0])
        omises = 0
        for c in sorted(visibles, key=lambda c: c.nom):
            ligne = f"- {c.nom} : {c.description}"
            cout = self._compter(ligne)
            if utilise + cout > self._budget:
                omises += 1
                continue
            lignes.append(ligne)
            utilise += cout
        signaler(
            "competences.catalogue", agent=self._agent, presentes=len(lignes) - 1,
            omises=omises, tokens=utilise,
        )  # fmt: skip
        if len(lignes) == 1:
            return None
        return "<competences>\n" + "\n".join(lignes) + "\n</competences>"


def visible(competence: Competence, agent: str | None) -> bool:
    """Une compétence est visible de son agent, de tous si elle est partagée ou si elle
    appartient au propriétaire humain (``agent`` vide)."""
    return competence.partagee or competence.agent in (None, agent)


class OutilCompetence:
    """Outil ``competence`` : charge le contenu complet d'une compétence (EF-CMPT-02)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Outil": "0.1.0"}

    def __init__(self, magasin: Competences, agent: str) -> None:
        self._magasin = magasin
        self._agent = agent

    def decrire(self) -> dict[str, Any]:
        return {
            "nom": "competence",
            "description": (
                "Charge le contenu complet d'une compétence (étapes, règles, exemples) "
                "listée dans tes consignes. Charge-la avant d'appliquer la procédure ; elle "
                "reste dans ton contexte jusqu'à la fin de la carte."
            ),
            "parametres": {
                "type": "object",
                "properties": {
                    "nom": {"type": "string", "description": "Nom de la compétence."},
                },
                "required": ["nom"],
            },
            "categories": ["lecture"],
            "plateformes": ["*"],
        }

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        agent = str(contexte.get("agent") or self._agent)
        nom = normaliser_nom(str(parametres.get("nom") or ""))
        if not nom:
            return "Erreur : donne le nom d'une compétence."
        competence = await self._magasin.lire(nom)
        if (
            competence is None
            or competence.statut is not StatutCompetence.ACTIVE
            or not visible(competence, agent)
        ):
            noms = ", ".join(c.nom for c in await self._magasin.lister(agent)) or "aucune"
            return f"Erreur : compétence « {nom} » inconnue. Disponibles : {noms}."
        signaler("competences.chargee", agent=agent, competence=nom, version=competence.version)
        return (
            f'{BALISE_COMPETENCE}nom="{competence.nom}" version="{competence.version}">\n'
            f"{competence.contenu.strip()}\n</competence>"
        )


def resumer(competences: Sequence[Competence]) -> list[dict[str, Any]]:
    """Vue courte (nom, version, description) pour l'annuaire des agents (EF-AGT-06)."""
    return [
        {"nom": c.nom, "version": c.version, "description": c.description, "agent": c.agent}
        for c in sorted(competences, key=lambda c: c.nom)
    ]
