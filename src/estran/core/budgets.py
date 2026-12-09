"""Budgets de coût et de tokens (lot 4, ADR 0019 ; EF-BUD-01 à 04, 06).

``budgets.yaml``, relu à chaud, fixe des plafonds :

- **par carte** : coût (le champ ``budget`` de la carte prime) et tokens d'une carte ;
- **par jour, par mois ou au total** : pour toute l'installation, par agent et par projet.

Chaque appel de modèle est comptabilisé avec le coût calculé par le registre, cache compris
(EF-BUD-02 ; un modèle local a un prix nul ou un coût énergétique déclaré, EF-BUD-06), par
:class:`GenerateurBudgete`, qui enveloppe ``AppelModeles`` : exécution, validation et
contrôle passent tous par lui.

À ``seuil_alerte`` (80 % par défaut) d'un plafond, le propriétaire est alerté une fois par
période ; à 100 %, les nouvelles boucles concernées ne démarrent plus et la boucle en cours
s'arrête (EF-BUD-03). Les jours et les mois suivent l'heure locale de la machine.

Une carte dont le coût estimé (moyenne des dernières cartes de l'agent, ou estimation donnée)
dépasse ``confirmation_au_dela`` attend la confirmation du propriétaire avant de démarrer
(EF-BUD-04).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from estran.core.appel_modeles import ResultatAppel
from estran.core.evenements import attributs_contexte, signaler
from estran.core.registre_modeles import Role
from estran.core.yaml_source import lire_yaml, valider
from estran.interfaces.stockage import RegistreConsommation
from estran.interfaces.types import (
    Carte,
    Consommation,
    MessageModele,
    Niveau,
    StatutEvenement,
)

__all__ = [
    "PREFIXE_MOTIF_BUDGET",
    "ConfigBudgets",
    "EtatPlafond",
    "GardienBudgets",
    "GenerateurBudgete",
    "Periode",
    "charger_budgets",
]

#: Début du motif d'une carte bloquée par un plafond de période : le superviseur la débloque
#: quand la période suivante commence.
PREFIXE_MOTIF_BUDGET = "[budget]"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Plafond(_Strict):
    cout: float | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)


class Plafonds(_Strict):
    jour: Plafond | None = None
    mois: Plafond | None = None
    total: Plafond | None = None


class ConfigBudgets(_Strict):
    """Contenu de ``budgets.yaml``."""

    version_format: int = 1
    #: Fraction d'un plafond à partir de laquelle le propriétaire est alerté.
    seuil_alerte: float = Field(default=0.8, gt=0, lt=1)
    #: Coût estimé d'une carte au-delà duquel elle attend une confirmation (EF-BUD-04).
    confirmation_au_dela: float | None = Field(default=None, ge=0)
    #: Plafond d'une carte ; le champ ``budget`` de la carte remplace le coût.
    carte: Plafond = Field(default_factory=Plafond)
    #: Plafonds de toute l'installation.
    global_: Plafonds = Field(default_factory=Plafonds, alias="global")
    agents: dict[str, Plafonds] = Field(default_factory=dict)
    projets: dict[str, Plafonds] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def charger_budgets(fichier: Path) -> ConfigBudgets:
    """Charge ``budgets.yaml`` ; absent, aucun plafond hors celui des cartes."""
    if not fichier.is_file():
        return ConfigBudgets()
    return valider(lire_yaml(fichier), ConfigBudgets)


class Periode(StrEnum):
    JOUR = "jour"
    MOIS = "mois"
    TOTAL = "total"


def debut_periode(periode: Periode, instant: datetime) -> datetime | None:
    """Début du jour ou du mois local contenant ``instant`` ; ``None`` pour le total."""
    if periode is Periode.TOTAL:
        return None
    local = instant.astimezone()
    debut = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if periode is Periode.MOIS:
        debut = debut.replace(day=1)
    return debut.astimezone(UTC)


@dataclass(frozen=True)
class EtatPlafond:
    """Où en est un plafond : consommation, limite et fraction atteinte."""

    portee: str  # global, agent ou projet
    cible: str | None
    periode: Periode
    mesure: str  # cout ou tokens
    consomme: float
    limite: float
    debut: datetime | None

    @property
    def fraction(self) -> float:
        if self.limite <= 0:
            return 1.0
        return self.consomme / self.limite

    @property
    def atteint(self) -> bool:
        return self.consomme >= self.limite

    @property
    def libelle(self) -> str:
        qui = "toute l'installation" if self.portee == "global" else f"{self.portee} {self.cible}"
        periode = {"jour": "du jour", "mois": "du mois", "total": "total"}[self.periode]
        return f"budget {periode} ({self.mesure}) de {qui}"

    def decrire(self) -> str:
        if self.mesure == "cout":
            valeurs = f"{self.consomme:.4f} / {self.limite:.4f}"
        else:
            valeurs = f"{int(self.consomme)} / {int(self.limite)} tokens"
        return f"{self.libelle} : {valeurs} ({self.fraction:.0%})"


Notifier = Callable[[str], Awaitable[None]]


class GardienBudgets:
    """Applique les plafonds de ``budgets.yaml`` à partir du registre de consommation."""

    def __init__(
        self,
        config: ConfigBudgets,
        registre: RegistreConsommation,
        *,
        notifier: Notifier | None = None,
        horloge: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config
        self._registre = registre
        self._notifier = notifier
        self._horloge = horloge or (lambda: datetime.now(UTC))

    def remplacer_config(self, config: ConfigBudgets) -> None:
        self.config = config

    def definir_notifier(self, notifier: Notifier | None) -> None:
        self._notifier = notifier

    # --- Plafonds de période ----------------------------------------------------------------

    def _plafonds(
        self, agent: str | None, projet: str | None
    ) -> list[tuple[str, str | None, Plafonds]]:
        liste: list[tuple[str, str | None, Plafonds]] = [("global", None, self.config.global_)]
        if agent is not None and agent in self.config.agents:
            liste.append(("agent", agent, self.config.agents[agent]))
        if projet is not None and projet in self.config.projets:
            liste.append(("projet", projet, self.config.projets[projet]))
        return liste

    async def etats(
        self, agent: str | None = None, projet: str | None = None, *, tous: bool = False
    ) -> list[EtatPlafond]:
        """État des plafonds qui s'appliquent ; ``tous`` : ceux de tous les agents et projets."""
        maintenant = self._horloge()
        portees = self._plafonds(agent, projet)
        if tous:
            portees = [("global", None, self.config.global_)]
            portees += [("agent", a, p) for a, p in sorted(self.config.agents.items())]
            portees += [("projet", n, p) for n, p in sorted(self.config.projets.items())]
        etats: list[EtatPlafond] = []
        for portee, cible, plafonds in portees:
            for periode in Periode:
                plafond: Plafond | None = getattr(plafonds, periode.value)
                if plafond is None or (plafond.cout is None and plafond.tokens is None):
                    continue
                debut = debut_periode(periode, maintenant)
                cout, tokens = await self._registre.totaux(
                    depuis=debut,
                    agent=cible if portee == "agent" else None,
                    projet=cible if portee == "projet" else None,
                )
                if plafond.cout is not None:
                    etats.append(
                        EtatPlafond(portee, cible, periode, "cout", cout, plafond.cout, debut)
                    )
                if plafond.tokens is not None:
                    etats.append(
                        EtatPlafond(portee, cible, periode, "tokens", tokens, plafond.tokens, debut)
                    )
        return etats

    async def motif_blocage(self, agent: str | None, projet: str | None) -> str | None:
        """Motif si un plafond de période qui concerne cet agent ou ce projet est atteint."""
        atteints = [e for e in await self.etats(agent, projet) if e.atteint]
        if not atteints:
            return None
        return f"{PREFIXE_MOTIF_BUDGET} " + " ; ".join(e.decrire() for e in atteints) + "."

    # --- Carte ----------------------------------------------------------------------------

    def motif_carte(self, carte: Carte, cout: float, tokens: int) -> str | None:
        """Plafond de la carte atteint par la boucle en cours."""
        limite_cout = carte.budget if carte.budget is not None else self.config.carte.cout
        if limite_cout is not None and cout >= limite_cout:
            return f"Budget atteint : {cout:.4f} pour {limite_cout:.4f} prévus."
        limite_tokens = self.config.carte.tokens
        if limite_tokens is not None and tokens >= limite_tokens:
            return f"Budget de tokens atteint : {tokens} pour {limite_tokens} prévus."
        return None

    async def reste_carte(self, carte: Carte) -> float | None:
        """Ce qui reste du plafond de coût de la carte, d'après le registre (sous-agents
        compris) ; ``None`` sans plafond."""
        limite = carte.budget if carte.budget is not None else self.config.carte.cout
        if limite is None:
            return None
        depense, _ = await self._registre.totaux(carte=carte.id)
        return max(0.0, limite - depense)

    async def estimer_carte(self, agent: str) -> float | None:
        """Coût estimé d'une carte : moyenne des dernières cartes de l'agent."""
        return await self._registre.cout_moyen_carte(agent)

    async def cout_moyen_cartes(self, cartes: Sequence[str]) -> tuple[float | None, int]:
        """Coût moyen des cartes données qui ont consommé, et leur nombre (EF-BUD-05)."""
        couts = [c for c in [(await self._registre.totaux(carte=i))[0] for i in cartes] if c > 0]
        if not couts:
            return None, 0
        return sum(couts) / len(couts), len(couts)

    def plafond_mensuel(self, agent: str | None = None) -> float | None:
        """Plafond de coût du mois : celui de l'agent s'il en a un, sinon le global."""
        if agent is not None and agent in self.config.agents:
            mois = self.config.agents[agent].mois
            if mois is not None and mois.cout is not None:
                return mois.cout
        mois = self.config.global_.mois
        return mois.cout if mois is not None else None

    async def confirmation_requise(self, agent: str) -> float | None:
        """Coût estimé si la carte doit être confirmée avant de démarrer (EF-BUD-04)."""
        seuil = self.config.confirmation_au_dela
        if seuil is None:
            return None
        estimation = await self.estimer_carte(agent)
        if estimation is not None and estimation > seuil:
            return estimation
        return None

    # --- Comptabilité et alertes ----------------------------------------------------------

    async def comptabiliser(self, consommation: Consommation) -> None:
        """Enregistre un appel, puis alerte aux seuils franchis (une fois par période)."""
        await self._registre.enregistrer(consommation)
        for etat in await self.etats(consommation.agent, consommation.projet):
            if etat.fraction < self.config.seuil_alerte:
                continue
            palier = "100" if etat.atteint else "seuil"
            debut = etat.debut.date().isoformat() if etat.debut else "total"
            cle = f"{etat.portee}:{etat.cible or '*'}:{etat.periode}:{etat.mesure}:{debut}:{palier}"
            if not await self._registre.marquer_alerte(cle):
                continue
            signaler(
                "budget.alerte", portee=etat.portee, cible=etat.cible, periode=etat.periode.value,
                mesure=etat.mesure, fraction=round(etat.fraction, 3),
                statut=StatutEvenement.ERREUR if etat.atteint else StatutEvenement.OK,
            )  # fmt: skip
            if etat.atteint:
                texte = f"Plafond atteint, les boucles concernées s'arrêtent : {etat.decrire()}."
            else:
                texte = f"Alerte budget : {etat.decrire()}."
            if self._notifier is not None:
                try:
                    await self._notifier(texte)
                except Exception as exc:  # une alerte ratée ne doit pas casser la boucle
                    signaler("budget.notification", statut=StatutEvenement.ERREUR, erreur=str(exc))


class GenerateurBudgete:
    """Enveloppe d'``AppelModeles`` qui comptabilise chaque appel (EF-BUD-02).

    L'agent, le projet, la carte et la boucle viennent du contexte d'événements posé par la
    boucle (``contexte(agent=…, projet=…, carte=…, boucle=…)``).
    """

    def __init__(
        self,
        generateur: Any,
        gardien: GardienBudgets,
        agent: str,
        *,
        imputation: Callable[[str | None], str | None] | None = None,
        carte_imputee: str | None = None,
    ) -> None:
        self._generateur = generateur
        self._gardien = gardien
        self._agent = agent
        #: Carte → agent à qui imputer le coût ; une carte déléguée est payée par l'agent
        #: demandeur (EF-COO-05, ADR 0028).
        self.imputation = imputation
        #: Carte à laquelle rattacher toute la consommation : celle de l'agent parent pour un
        #: sous-agent, dont la mission entame le budget de cette carte (ADR 0029).
        self.carte_imputee = carte_imputee

    async def _compter(self, appel: ResultatAppel) -> ResultatAppel:
        attributs = attributs_contexte()
        r = appel.reponse
        carte = self.carte_imputee or attributs.get("carte")
        payeur = self.imputation(carte) if self.imputation is not None else None
        await self._gardien.comptabiliser(
            Consommation(
                agent=str(payeur or attributs.get("agent") or self._agent),
                projet=attributs.get("projet"),
                carte=carte,
                boucle=attributs.get("boucle"),
                modele=appel.modele,
                tokens_entree=r.tokens_entree,
                tokens_sortie=r.tokens_sortie,
                cout=r.cout,
            )
        )
        return appel

    async def generer_pour_niveau(
        self,
        niveau: Niveau,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        appel = await self._generateur.generer_pour_niveau(
            niveau, messages, outils, parametres, agent
        )
        return await self._compter(appel)

    async def generer_pour_modele(
        self,
        nom: str,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        appel = await self._generateur.generer_pour_modele(nom, messages, outils, parametres, agent)
        return await self._compter(appel)

    async def generer_pour_role(
        self,
        role: Role,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
        agent: str | None = None,
    ) -> ResultatAppel:
        appel = await self._generateur.generer_pour_role(role, messages, outils, parametres, agent)
        return await self._compter(appel)
