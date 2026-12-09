"""Appel d'un modèle avec réessais et repli (ET-BCL-02, EF-ROUT-04).

Pour un niveau ou un rôle, le registre donne une liste ordonnée de modèles. Chaque modèle
est essayé à son tour :

- erreur temporaire (réseau, délai dépassé, serveur surchargé) : réessai avec délai
  exponentiel et aléa, ``parametres.reessais`` fois au total (3 par défaut), puis repli ;
- quota atteint ou modèle mal configuré (clé absente, modèle inconnu du fournisseur) :
  repli immédiat sur le modèle suivant ;
- erreur permanente (requête invalide, contexte trop long) : remontée telle quelle, car un
  autre modèle échouerait de même ; l'escalade éventuelle relève du routeur.

Le noyau ne connaît pas les implémentations : une fabrique injectée crée le
``FournisseurModele`` de chaque entrée du registre (ET-ARC-01).
"""

from __future__ import annotations

import asyncio
import contextlib
import random
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from estran.core.evenements import attributs_appel_modele, span
from estran.core.registre_modeles import ConfigModeles, EntreeModele, Role, estimer_tokens
from estran.interfaces.erreurs import (
    ErreurConfiguration,
    ErreurPermanente,
    ErreurQuota,
    ErreurTemporaire,
)
from estran.interfaces.modeles import FournisseurModele
from estran.interfaces.types import MessageModele, Niveau, ReponseModele

FabriqueFournisseur = Callable[[EntreeModele], FournisseurModele]


@dataclass(frozen=True)
class PolitiqueDelai:
    """Délai exponentiel avec aléa entre deux essais d'un même modèle."""

    initial_s: float = 1.0
    facteur: float = 2.0
    maximum_s: float = 30.0

    def delai(self, essai: int, alea: float) -> float:
        """Délai avant l'essai ``essai + 1`` ; ``alea`` dans [0, 1[ (« jitter » égal)."""
        base = min(self.maximum_s, self.initial_s * self.facteur ** (essai - 1))
        return base / 2 + base / 2 * alea


class Tentative(BaseModel):
    modele: str
    essai: int
    erreur: str | None = None
    type_erreur: str | None = None


class ResultatAppel(BaseModel):
    reponse: ReponseModele
    modele: str
    tentatives: list[Tentative] = Field(default_factory=list)


class ErreurModelesIndisponibles(ErreurTemporaire):
    """Tous les modèles de la chaîne ont échoué ; ``tentatives`` détaille chaque essai."""

    def __init__(self, message: str, tentatives: list[Tentative]) -> None:
        super().__init__(message)
        self.tentatives = tentatives


@dataclass
class AppelModeles:
    """Point d'entrée unique des appels de modèles, pour la boucle et les modules."""

    config: ConfigModeles
    fabrique: FabriqueFournisseur
    politique: PolitiqueDelai = field(default_factory=PolitiqueDelai)
    attendre: Callable[[float], Awaitable[None]] = asyncio.sleep
    alea: Callable[[], float] = random.random
    _fournisseurs: dict[str, tuple[EntreeModele, FournisseurModele]] = field(
        default_factory=dict, init=False, repr=False
    )
    #: Tour d'un modèle partagé entre les agents (modèle local, EF-AGT-04, ADR 0040) ;
    #: ``None`` pour un modèle sans file. L'attente ne compte pas dans le délai de l'appel.
    tour: Callable[[EntreeModele], AbstractAsyncContextManager[Any] | None] | None = None

    def remplacer_config(self, config: ConfigModeles) -> None:
        """Applique une nouvelle configuration déjà validée (EF-MOD-07)."""
        self.config = config
        self._fournisseurs.clear()

    def fournisseur(self, entree: EntreeModele) -> FournisseurModele:
        connu = self._fournisseurs.get(entree.nom)
        if connu is None or connu[0] != entree:
            connu = (entree, self.fabrique(entree))
            self._fournisseurs[entree.nom] = connu
        return connu[1]

    async def generer_pour_niveau(
        self,
        niveau: Niveau,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        chaine = filtrer_fenetre(self.config.modeles_pour_niveau(niveau, agent), messages)
        return await self.generer_avec(chaine, messages, outils, parametres)

    async def generer_pour_modele(
        self,
        nom: str,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        """Un modèle forcé par le propriétaire, puis ses replis (EF-ROUT-08)."""
        try:
            chaine = self.config.registre.chaine_repli(nom)
        except (ErreurConfiguration, ValueError) as exc:
            raise ErreurPermanente(f"Modèle forcé inutilisable : {nom!r} ({exc})") from exc
        return await self.generer_avec(chaine, messages, outils, parametres)

    async def compter_pour_niveau(
        self, niveau: Niveau, messages: Sequence[MessageModele], agent: str | None = None
    ) -> tuple[int, int]:
        """Taille de ``messages`` pour le premier modèle du niveau, et sa fenêtre (EF-CMP-01).

        Tokenizer du modèle (API du fournisseur ou local) ; estimation prudente en repli.
        """
        entree = self.config.modeles_pour_niveau(niveau, agent)[0]
        return await self.fournisseur(entree).compter_tokens(messages), entree.fenetre

    async def generer_pour_role(
        self,
        role: Role,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        chaine = self.config.modeles_pour_role(role, agent)
        return await self.generer_avec(chaine, messages, outils, parametres)

    async def generer_avec(
        self,
        chaine: Sequence[EntreeModele],
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ResultatAppel:
        """Essaie chaque modèle de ``chaine`` ; un span ``modeles.appel`` couvre le tout."""
        with span("modeles.appel", chaine=[m.nom for m in chaine]) as appel:
            resultat = await self._generer_avec(chaine, messages, outils, parametres)
            appel.definir(modele=resultat.modele, tentatives=len(resultat.tentatives))
            return resultat

    async def _generer_un(
        self,
        entree: EntreeModele,
        essai: int,
        fournisseur: FournisseurModele,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]],
        parametres: dict[str, Any] | None,
    ) -> ReponseModele:
        """Un essai d'un modèle, dans un span enfant aux attributs GenAI (EF-MON-01).

        Un modèle partagé attend d'abord son tour (``tour``), hors du span et du délai."""
        tour = self.tour(entree) if self.tour is not None else None
        async with tour if tour is not None else contextlib.nullcontext():
            return await self._generer_un_tour(
                entree, essai, fournisseur, messages, outils, parametres
            )

    async def _generer_un_tour(
        self,
        entree: EntreeModele,
        essai: int,
        fournisseur: FournisseurModele,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]],
        parametres: dict[str, Any] | None,
    ) -> ReponseModele:
        with span(
            "modeles.generer",
            modele=entree.nom,
            essai=essai,
            **attributs_appel_modele(
                modele=entree.identifiant, fournisseur=str(entree.fournisseur)
            ),
        ) as essai_span:
            async with asyncio.timeout(entree.parametres.delai_s):
                reponse = await fournisseur.generer(messages, outils, parametres)
            essai_span.definir(
                **attributs_appel_modele(
                    modele=entree.identifiant,
                    fournisseur=str(entree.fournisseur),
                    tokens_entree=reponse.tokens_entree,
                    tokens_sortie=reponse.tokens_sortie,
                    cout=reponse.cout,
                )
            )
            return reponse

    async def _generer_avec(
        self,
        chaine: Sequence[EntreeModele],
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]],
        parametres: dict[str, Any] | None,
    ) -> ResultatAppel:
        tentatives: list[Tentative] = []
        for entree in chaine:
            fournisseur = self.fournisseur(entree)
            essais = entree.parametres.reessais
            for essai in range(1, essais + 1):
                try:
                    reponse = await self._generer_un(
                        entree, essai, fournisseur, messages, outils, parametres
                    )
                except TimeoutError:
                    erreur: Exception = ErreurTemporaire(
                        f"Délai de {entree.parametres.delai_s:g} s dépassé."
                    )
                except (ErreurTemporaire, ErreurQuota, ErreurConfiguration) as exc:
                    erreur = exc
                except ErreurPermanente as exc:
                    tentatives.append(_tentative(entree, essai, exc))
                    raise
                else:
                    tentatives.append(Tentative(modele=entree.nom, essai=essai))
                    return ResultatAppel(reponse=reponse, modele=entree.nom, tentatives=tentatives)

                tentatives.append(_tentative(entree, essai, erreur))
                if not isinstance(erreur, ErreurTemporaire) or essai == essais:
                    break  # quota, configuration ou essais épuisés : modèle suivant
                await self.attendre(self.politique.delai(essai, self.alea()))

        noms = ", ".join(m.nom for m in chaine) or "(aucun)"
        derniere = tentatives[-1].erreur if tentatives else "aucun modèle configuré"
        raise ErreurModelesIndisponibles(
            f"Aucun modèle disponible parmi : {noms}. Dernière erreur : {derniere}",
            tentatives,
        )


def filtrer_fenetre(
    chaine: Sequence[EntreeModele], messages: Sequence[MessageModele]
) -> list[EntreeModele]:
    """Modèles dont la fenêtre couvre le contexte estimé (spécifications 6.2).

    Si aucun ne la couvre, la chaîne est gardée telle quelle : le fournisseur dira si le
    contexte est trop long, et la compaction (lot 2) doit l'avoir évité.
    """
    besoin = sum(estimer_tokens(str(m.contenu)) for m in messages)
    retenus = [m for m in chaine if m.fenetre >= besoin + m.sortie_max // 4]
    return retenus or list(chaine)


def _tentative(entree: EntreeModele, essai: int, erreur: Exception) -> Tentative:
    return Tentative(
        modele=entree.nom,
        essai=essai,
        erreur=str(erreur),
        type_erreur=type(erreur).__name__,
    )
