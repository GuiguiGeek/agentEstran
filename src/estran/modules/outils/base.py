"""Socle des outils intégrés : fiche déclarative et ressources partagées (ADR 0023)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Protocol

from estran.core.outils import ConfigOutils, EspaceFichiers, nom_sur
from estran.interfaces.communication import Canal
from estran.interfaces.erreurs import ErreurPermanente
from estran.interfaces.outils import BacASable
from estran.interfaces.stockage import Kanban
from estran.interfaces.types import CategorieAction

__all__ = ["EnvoiDirect", "MissionSousAgent", "OutilBase", "RessourcesOutils", "SourceRag"]


class EnvoiDirect(Protocol):
    """Ce que l'outil de messagerie attend du bus : ``BusSQLite`` le fournit (lot 6)."""

    async def envoyer_direct(
        self, destinataires: Sequence[str], contenu: str, **champs: Any
    ) -> Any: ...


class SourceRag(Protocol):
    """Ce que l'outil RAG attend du moteur : ``MoteurRag`` le fournit."""

    async def contexte(self, requete: str, budget_tokens: int = 2000, k: int = 10) -> str: ...


@dataclass
class MissionSousAgent:
    """Outils d'un sous-agent : chaque dépôt git touché a son arbre éphémère (ADR 0094)."""

    id: str
    #: Projet du parent (celui de ses dossiers de travail et de ses dépôts préparés).
    projet: str | None
    #: Dépôts ouverts dans un arbre éphémère : nom → commit de départ.
    arbres_git: dict[str, str] = field(default_factory=dict)


@dataclass
class RessourcesOutils:
    """Ce dont les outils ont besoin ; une ressource absente retire les outils qui en
    dépendent du catalogue (la messagerie arrive avec le lot 6)."""

    agent: str
    dossier_agent: Path
    config: Callable[[], ConfigOutils]
    systeme: str
    bac: BacASable | None = None
    kanban: Kanban | None = None
    canal: Canal | None = None
    rag: Callable[[], SourceRag] | None = None
    bus: EnvoiDirect | None = None
    #: Tour dans la file « cpu » des ressources partagées (EF-AGT-04, ADR 0040).
    file_cpu: Callable[[], AbstractAsyncContextManager[Any]] | None = None
    #: Lecture d'un secret du coffre (jetons des dépôts git, ADR 0070) ; ``None`` = aucun.
    lire_secret: Callable[[str], str | None] | None = None
    #: Renseigné dans le processus d'un sous-agent : git travaille dans un arbre éphémère.
    sous_agent: MissionSousAgent | None = None
    #: Branches de sous-agents relues avec ``git_etat`` (« dépôt:commit »), préalable à
    #: ``git_integrer``.
    relus_git: set[str] = field(default_factory=set)

    def dossier_travail(self, projet: str | None) -> Path:
        return self.dossier_agent / "travail" / nom_sur(projet or "general")

    def espace(self, projet: str | None) -> EspaceFichiers:
        espace = EspaceFichiers(self.dossier_travail(projet), self.config().dossiers_projet(projet))
        espace.preparer()
        return espace


class OutilBase:
    """Outil décrit par des attributs de classe ; ``decrire`` les assemble (EF-OUT-01)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"Outil": "0.1.0"}
    NOM: ClassVar[str]
    DESCRIPTION: ClassVar[str]
    PARAMETRES: ClassVar[dict[str, Any]] = {"type": "object", "properties": {}}
    CATEGORIES: ClassVar[tuple[CategorieAction, ...]]
    PLATEFORMES: ClassVar[tuple[str, ...]] = ("*",)
    CONSEQUENCES: ClassVar[str] = ""
    #: ``False`` : l'outil ne passe pas par le contrôleur indépendant (ADR 0057), par exemple
    #: une notification au seul propriétaire. Les règles de politique.yaml s'appliquent.
    CONTROLE_INDEPENDANT: ClassVar[bool] = True

    def __init__(self, ressources: RessourcesOutils) -> None:
        self.r = ressources

    def decrire(self) -> dict[str, Any]:
        fiche: dict[str, Any] = {
            "nom": self.NOM,
            "description": self.DESCRIPTION,
            "parametres": self.PARAMETRES,
            "categories": [c.value for c in self.CATEGORIES],
            "plateformes": list(self.PLATEFORMES),
        }
        if self.CONSEQUENCES:
            fiche["consequences"] = self.CONSEQUENCES
        if not self.CONTROLE_INDEPENDANT:
            fiche["controle"] = False
        return fiche

    async def executer(self, parametres: dict[str, Any], contexte: dict[str, Any]) -> Any:
        raise NotImplementedError

    @staticmethod
    def texte(parametres: dict[str, Any], nom: str, *, requis: bool = True) -> str:
        valeur = parametres.get(nom)
        if valeur is None or valeur == "":
            if requis:
                raise ErreurPermanente(f"Paramètre « {nom} » manquant.")
            return ""
        if not isinstance(valeur, str):
            raise ErreurPermanente(f"Paramètre « {nom} » : texte attendu.")
        return valeur

    @staticmethod
    def entier(parametres: dict[str, Any], nom: str, defaut: int, mini: int, maxi: int) -> int:
        valeur = parametres.get(nom, defaut)
        if valeur is None:
            return defaut
        try:
            return max(mini, min(maxi, int(valeur)))
        except (TypeError, ValueError):
            raise ErreurPermanente(f"Paramètre « {nom} » : nombre entier attendu.") from None

    @classmethod
    def disponible(cls, ressources: RessourcesOutils) -> bool:
        """L'outil a ce qu'il lui faut (sinon il n'est pas inscrit au catalogue)."""
        return True
