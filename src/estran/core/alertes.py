"""Alertes du superviseur : règles par défaut, paramétrables, envoyées et affichées.

Exigences : EF-ALR-01 (règles par défaut), EF-ALR-02 (seuils, canaux, plages de silence),
EF-ALR-03 (Telegram, e-mail en secours, tableau de bord). Décisions : ADR 0035.

Deux sortes de règles :

- **à état**, réévaluées toutes les ``periode_s`` : taux d'erreur anormal, agent muet,
  disque presque plein, fournisseur de modèle indisponible, approbation en attente, point de
  sauvegarde non créé (résolue par le point réussi suivant, ADR 0058). Une
  alerte reste ouverte tant que sa condition dure, puis se résout seule ;
- **ponctuelles**, nées d'un événement du bus : budget à 80 % ou 100 % (``budget.alerte``),
  boucle sans progrès (``boucle.coupe_circuit``). Elles restent ouvertes jusqu'à
  l'acquittement du propriétaire.

Le moteur est un puits du bus du superviseur, qui reçoit les événements de tous les agents :
``recevoir`` ne fait que garder les événements utiles (ET-OBS-02 : jamais de blocage). Les
alertes sont écrites dans le registre (``commun.db``), envoyées par les canaux du centre de
contrôle hors des plages de silence (les critiques passent, sauf réglage contraire), puis
rappelées toutes les ``rappel_minutes`` tant qu'elles ne sont ni résolues ni acquittées. Une
alerte tue pendant un silence part à la fin de celui-ci si elle est toujours ouverte.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import threading
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any, ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from estran.core.cron import fuseau
from estran.core.evenements import GENAI_FOURNISSEUR, signaler
from estran.core.yaml_source import lire_yaml, valider
from estran.interfaces.stockage import RegistreAlertes
from estran.interfaces.systeme import MesureMachine
from estran.interfaces.types import (
    Alerte,
    DemandeApprobation,
    Evenement,
    GraviteAlerte,
    StatutEvenement,
)

__all__ = [
    "EVENEMENTS_ALERTES",
    "ConfigAlertes",
    "MoteurAlertes",
    "PlageSilence",
    "SondesAlertes",
    "charger_alertes",
    "en_silence",
]

#: Événements des agents utiles aux règles (transmis même télémétrie coupée).
EVENEMENTS_ALERTES = frozenset(
    {"budget.alerte", "boucle.coupe_circuit", "modeles.generer", "modeles.appel"}
)
#: Règles ponctuelles : résolues par l'acquittement, pas par la disparition d'une condition.
REGLES_PONCTUELLES = frozenset({"budget", "sans_progres"})
_HEURE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
JOURS = ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Configuration ------------------------------------------------------------------------


class PlageSilence(_Strict):
    """Plage sans envoi (EF-ALR-02) ; ``fin`` avant ``debut`` : la plage passe minuit."""

    debut: str = Field(examples=["22:00"])
    fin: str = Field(examples=["07:00"])
    #: Jours où la plage commence (``lun`` … ``dim``) ; vide : tous les jours.
    jours: list[str] = Field(default_factory=list)

    @field_validator("debut", "fin")
    @classmethod
    def _heure(cls, valeur: str) -> str:
        if not _HEURE.match(valeur):
            raise ValueError(f"heure « {valeur} » invalide : format HH:MM, par exemple 22:00.")
        return valeur

    @field_validator("jours")
    @classmethod
    def _jours(cls, valeur: list[str]) -> list[str]:
        for jour in valeur:
            if jour not in JOURS:
                raise ValueError(f"jour « {jour} » invalide : {', '.join(JOURS)}.")
        return valeur

    def contient(self, local: datetime) -> bool:
        debut = time.fromisoformat(self.debut)
        fin = time.fromisoformat(self.fin)
        heure = local.time()
        if debut <= fin:
            dedans, jour_debut = debut <= heure < fin, local
        elif heure >= debut:
            dedans, jour_debut = True, local
        else:
            dedans, jour_debut = heure < fin, local - timedelta(days=1)
        return dedans and (not self.jours or JOURS[jour_debut.weekday()] in self.jours)


class Regle(_Strict):
    actif: bool = True
    gravite: GraviteAlerte = GraviteAlerte.AVERTISSEMENT
    #: Canaux d'envoi par nom (``telegram``, ``email``) dans l'ordre, le suivant servant de
    #: secours ; ``null`` : tous les canaux actifs ; ``[]`` : tableau de bord seulement.
    canaux: list[str] | None = None
    #: Renvoi tant que l'alerte reste ouverte et non acquittée ; ``null`` : un seul envoi.
    rappel_minutes: float | None = Field(default=None, gt=0)


class RegleBudget(Regle):
    #: Le gardien des budgets envoie déjà ces alertes depuis l'agent : par défaut, le
    #: superviseur les affiche seulement.
    canaux: list[str] | None = Field(default_factory=list)


class RegleErreurs(Regle):
    fenetre_minutes: int = Field(default=10, ge=1, le=1440)
    #: Part de spans en erreur (0 à 1) au-delà de laquelle le taux est anormal.
    taux: float = Field(default=0.25, gt=0, le=1)
    #: En dessous de ce nombre de spans dans la fenêtre, pas de conclusion.
    minimum: int = Field(default=20, ge=1)


class RegleSansProgres(Regle):
    pass


class RegleModuleMuet(Regle):
    #: Agent sans battement depuis plus longtemps (le superviseur le relance après
    #: ``battement_max_s`` ; l'alerte dit que les relances n'y font rien).
    delai_s: float = Field(default=120.0, ge=10)
    gravite: GraviteAlerte = GraviteAlerte.CRITIQUE


class RegleDisque(Regle):
    #: Occupation (en %) du disque du dossier de données.
    seuil_pourcent: float = Field(default=90.0, gt=0, le=100)
    critique_pourcent: float = Field(default=97.0, gt=0, le=100)


class RegleFournisseur(Regle):
    #: Échecs d'affilée d'un fournisseur de modèles ; un succès résout l'alerte.
    echecs_consecutifs: int = Field(default=3, ge=1)


class RegleApprobation(Regle):
    #: Demande sans réponse depuis plus longtemps (la demande elle-même est déjà envoyée).
    delai_minutes: float = Field(default=30.0, gt=0)
    gravite: GraviteAlerte = GraviteAlerte.INFO


class RegleSauvegarde(Regle):
    """Point de sauvegarde non créé (secret probable, disque plein, dépôt verrouillé…)."""


class Regles(_Strict):
    budget: RegleBudget = Field(default_factory=RegleBudget)
    erreurs: RegleErreurs = Field(default_factory=RegleErreurs)
    sans_progres: RegleSansProgres = Field(default_factory=RegleSansProgres)
    module_muet: RegleModuleMuet = Field(default_factory=RegleModuleMuet)
    disque: RegleDisque = Field(default_factory=RegleDisque)
    fournisseur: RegleFournisseur = Field(default_factory=RegleFournisseur)
    approbation: RegleApprobation = Field(default_factory=RegleApprobation)
    sauvegarde: RegleSauvegarde = Field(default_factory=RegleSauvegarde)

    def regle(self, nom: str) -> Regle:
        valeur = getattr(self, nom, None)
        return valeur if isinstance(valeur, Regle) else Regle(actif=False)


class ConfigAlertes(_Strict):
    """Contenu de ``alertes.yaml`` (EF-ALR-02), relu à chaud par le superviseur."""

    version_format: int = 1
    actif: bool = True
    #: Période de réévaluation des règles à état.
    periode_s: float = Field(default=30.0, ge=5, le=3600)
    #: Fuseau des plages de silence (nom IANA) ; absent : celui de la machine.
    fuseau: str | None = None
    silence: list[PlageSilence] = Field(default_factory=list)
    #: Les alertes critiques passent-elles pendant les plages de silence ?
    critiques_pendant_silence: bool = True
    regles: Regles = Field(default_factory=Regles)

    @field_validator("fuseau")
    @classmethod
    def _fuseau(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            fuseau(valeur)
        return valeur


def charger_alertes(fichier: Path) -> ConfigAlertes:
    """Charge ``alertes.yaml`` ; absent, les règles par défaut."""
    if not fichier.is_file():
        return ConfigAlertes()
    return valider(lire_yaml(fichier), ConfigAlertes)


def en_silence(config: ConfigAlertes, instant: datetime) -> bool:
    local = instant.astimezone(fuseau(config.fuseau)) if config.fuseau else instant.astimezone()
    return any(p.contient(local) for p in config.silence)


# --- Sondes -------------------------------------------------------------------------------


class SondesAlertes(Protocol):
    """Ce que le superviseur sait de l'installation, lu à chaque évaluation."""

    def etats_agents(self) -> Mapping[str, Mapping[str, Any]]: ...

    def taux_erreurs(self, depuis: datetime) -> list[tuple[str, int, int]]:
        """``(agent, spans, spans en erreur)`` depuis ``depuis`` ; agent vide : superviseur.
        Bloquant (lecture SQLite) : appelé dans un fil."""
        ...

    def machine(self) -> MesureMachine | None: ...

    async def approbations_en_attente(self) -> list[DemandeApprobation]: ...

    # Facultatif : ``echec_sauvegarde() -> Mapping[str, Any] | None``, le dernier point de
    # sauvegarde non créé tant qu'aucun n'a réussi depuis. Sans elle, la règle ``sauvegarde``
    # ne constate rien.


#: Envoie un texte par les canaux nommés (``None`` : tous) ; vrai si un canal l'a pris.
Envoi = Callable[[str, Sequence[str] | None], Awaitable[bool]]


@dataclass
class _Fournisseur:
    echecs: int = 0
    derniere_erreur: str = ""
    agent: str | None = None


def _maintenant() -> datetime:
    return datetime.now(UTC)


LIBELLES_GRAVITE = {
    GraviteAlerte.CRITIQUE: "Alerte critique",
    GraviteAlerte.AVERTISSEMENT: "Alerte",
    GraviteAlerte.INFO: "Information",
}


def texte_alerte(alerte: Alerte, rappel: bool = False) -> str:
    entete = LIBELLES_GRAVITE[alerte.gravite] + (" (rappel)" if rappel else "")
    texte = f"{entete} : {alerte.titre}"
    if alerte.detail:
        texte += f"\n{alerte.detail}"
    return texte


# --- Moteur -------------------------------------------------------------------------------


class MoteurAlertes:
    """Évalue les règles, tient le registre et envoie les alertes (puits du bus)."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(
        self,
        config: ConfigAlertes,
        registre: RegistreAlertes,
        sondes: SondesAlertes,
        *,
        envoyer: Envoi | None = None,
        horloge: Callable[[], datetime] = _maintenant,
        recharger: Callable[[], ConfigAlertes | None] | None = None,
    ) -> None:
        self.config = config
        self.registre = registre
        self._sondes = sondes
        self._envoyer = envoyer
        self._horloge = horloge
        self._recharger = recharger
        self._verrou = threading.Lock()
        self._evenements: deque[Evenement] = deque(maxlen=10_000)
        self._fournisseurs: dict[str, _Fournisseur] = {}
        self._reveil: asyncio.Event | None = None

    # --- Puits ----------------------------------------------------------------------------

    def recevoir(self, evenement: Evenement) -> None:
        if evenement.nom in EVENEMENTS_ALERTES:
            with self._verrou:
                self._evenements.append(evenement)

    async def vider(self) -> None:
        return None

    # --- Évaluation -----------------------------------------------------------------------

    async def verifier(self) -> list[Alerte]:
        """Une évaluation complète ; rend les alertes ouvertes à cette occasion."""
        if self._recharger is not None:
            try:
                rechargee = self._recharger()
            except Exception as exc:  # l'ancienne configuration reste active
                signaler("alertes.rechargement", statut=StatutEvenement.ERREUR, erreur=str(exc))
            else:
                if rechargee is not None:
                    self.config = rechargee
        instant = self._horloge()
        with self._verrou:
            evenements = list(self._evenements)
            self._evenements.clear()
        if not self.config.actif:
            return []
        ouvertes: list[Alerte] = []
        for constat in self._ponctuelles(evenements):
            if self.config.regles.regle(constat.regle).actif:
                alerte, nouvelle = await self.registre.constater(constat, instant)
                if nouvelle:
                    ouvertes.append(alerte)
        constats = await self._a_etat(instant)
        actives = await self.registre.actives()
        for regle, liste in constats.items():
            cles = {c.cle for c in liste}
            for constat in liste:
                alerte, nouvelle = await self.registre.constater(constat, instant)
                if nouvelle:
                    ouvertes.append(alerte)
            for alerte in actives:
                if alerte.regle == regle and alerte.cle not in cles:
                    await self.registre.resoudre(alerte.id, instant)
                    signaler("alertes.resolue", regle=regle, cle=alerte.cle)
        for alerte in ouvertes:
            signaler(
                "alertes.ouverte", regle=alerte.regle, cle=alerte.cle,
                gravite=alerte.gravite.value, agent=alerte.agent,
            )  # fmt: skip
        await self._envoyer_dues(instant)
        return ouvertes

    def _ponctuelles(self, evenements: Sequence[Evenement]) -> list[Alerte]:
        constats: list[Alerte] = []
        for e in evenements:
            a = e.attributs
            agent = a.get("agent")
            if e.nom == "budget.alerte":
                atteint = e.statut is StatutEvenement.ERREUR
                fraction = a.get("fraction")
                pourcent = f"{round(float(fraction) * 100)} %" if fraction is not None else ""
                cible = a.get("cible") or "toute l'installation"
                regle = self.config.regles.budget
                constats.append(Alerte(
                    regle="budget",
                    cle=f"{a.get('portee')}:{cible}:{a.get('periode')}:{a.get('mesure')}:"
                        f"{'100' if atteint else 'seuil'}",
                    gravite=GraviteAlerte.CRITIQUE if atteint else regle.gravite,
                    titre=(f"Plafond de budget atteint ({a.get('portee')} {cible})" if atteint
                           else f"Budget à {pourcent} ({a.get('portee')} {cible})"),
                    detail=f"Période : {a.get('periode')}, mesure : {a.get('mesure')}.",
                    agent=agent,
                ))  # fmt: skip
            elif e.nom == "boucle.coupe_circuit":
                carte = a.get("carte") or "?"
                constats.append(Alerte(
                    regle="sans_progres", cle=f"{agent}:{carte}",
                    gravite=self.config.regles.sans_progres.gravite,
                    titre=f"Boucle sans progrès arrêtée ({agent or 'agent inconnu'})",
                    detail=str(a.get("motif") or "Coupe-circuit déclenché.")
                    + f" Carte {carte} bloquée.",
                    agent=agent,
                ))  # fmt: skip
            elif e.nom == "modeles.generer":
                nom = str(a.get(GENAI_FOURNISSEUR) or a.get("modele") or "inconnu")
                suivi = self._fournisseurs.setdefault(nom, _Fournisseur())
                if e.statut is StatutEvenement.ERREUR:
                    suivi.echecs += 1
                    suivi.derniere_erreur = str(
                        a.get("erreur.message") or a.get("erreur.type") or ""
                    )
                    suivi.agent = agent
                elif e.statut is StatutEvenement.OK:
                    suivi.echecs = 0
        return constats

    async def _a_etat(self, instant: datetime) -> dict[str, list[Alerte]]:
        regles = self.config.regles
        constats: dict[str, list[Alerte]] = {}
        if regles.erreurs.actif:
            constats["erreurs"] = await self._erreurs(instant)
        if regles.module_muet.actif:
            constats["module_muet"] = self._muets(instant)
        if regles.disque.actif:
            constats["disque"] = self._disque()
        if regles.fournisseur.actif:
            r = regles.fournisseur
            constats["fournisseur"] = [
                Alerte(
                    regle="fournisseur",
                    cle=nom,
                    gravite=r.gravite,
                    agent=s.agent,
                    titre=f"Fournisseur de modèles indisponible : {nom}",
                    detail=f"{s.echecs} échecs d'affilée. {s.derniere_erreur}".strip(),
                )
                for nom, s in sorted(self._fournisseurs.items())
                if s.echecs >= r.echecs_consecutifs
            ]
        if regles.approbation.actif:
            constats["approbation"] = await self._approbations(instant)
        if regles.sauvegarde.actif:
            constats["sauvegarde"] = self._sauvegarde()
        noms = ("erreurs", "module_muet", "disque", "fournisseur", "approbation", "sauvegarde")
        for nom in noms:
            # Règle coupée : ses alertes ouvertes se résolvent (liste vide).
            constats.setdefault(nom, [])
        return constats

    async def _erreurs(self, instant: datetime) -> list[Alerte]:
        r = self.config.regles.erreurs
        depuis = instant - timedelta(minutes=r.fenetre_minutes)
        try:
            lignes = await asyncio.to_thread(self._sondes.taux_erreurs, depuis)
        except Exception as exc:
            signaler("alertes.sonde", sonde="erreurs", statut=StatutEvenement.ERREUR,
                     erreur=str(exc))  # fmt: skip
            return []
        alertes = []
        for agent, total, erreurs in lignes:
            if total < r.minimum or erreurs / total < r.taux:
                continue
            qui = agent or "superviseur"
            alertes.append(Alerte(
                regle="erreurs", cle=qui, gravite=r.gravite, agent=agent or None,
                titre=f"Taux d'erreur anormal : {qui}",
                detail=f"{erreurs} spans en erreur sur {total} ({round(100 * erreurs / total)} %)"
                       f" en {r.fenetre_minutes} min ; seuil {round(100 * r.taux)} %.",
            ))  # fmt: skip
        return alertes

    def _muets(self, instant: datetime) -> list[Alerte]:
        r = self.config.regles.module_muet
        alertes = []
        for nom, suivi in sorted(self._sondes.etats_agents().items()):
            if suivi.get("etat") in ("arrete", "arret"):
                continue
            if suivi.get("etat") == "suspendu" and not suivi.get("pid"):
                continue  # suspendu durablement, donc arrêté (EF-AGT-05, ADR 0036)
            repere = suivi.get("dernier_battement") or suivi.get("demarre_le")
            if not repere:
                continue
            try:
                vu = datetime.fromisoformat(str(repere))
            except ValueError:
                continue
            if vu.tzinfo is None:
                vu = vu.replace(tzinfo=UTC)
            silence = (instant - vu).total_seconds()
            if silence <= r.delai_s:
                continue
            erreur = suivi.get("derniere_erreur")
            alertes.append(Alerte(
                regle="module_muet", cle=nom, gravite=r.gravite, agent=nom,
                titre=f"Agent muet : {nom}",
                detail=f"Aucun battement depuis {round(silence / 60)} min "
                       f"({suivi.get('redemarrages', 0)} redémarrage(s))."
                       + (f" Dernière erreur : {erreur}" if erreur else ""),
            ))  # fmt: skip
        return alertes

    def _disque(self) -> list[Alerte]:
        r = self.config.regles.disque
        mesure = self._sondes.machine()
        if mesure is None or mesure.disque_pourcent < r.seuil_pourcent:
            return []
        critique = mesure.disque_pourcent >= r.critique_pourcent
        return [Alerte(
            regle="disque", cle="donnees",
            gravite=GraviteAlerte.CRITIQUE if critique else r.gravite,
            titre=f"Disque presque plein : {round(mesure.disque_pourcent)} %",
            detail=f"Il reste {mesure.disque_libre_go} Go sur le disque du dossier de données.",
        )]  # fmt: skip

    def _sauvegarde(self) -> list[Alerte]:
        lire = getattr(self._sondes, "echec_sauvegarde", None)
        echec = lire() if lire is not None else None
        if not echec:
            return []
        erreur = str(echec.get("erreur") or "cause inconnue").split("\n", 1)[0]
        origine = str(echec.get("declencheur") or "?").replace("_", " ")
        return [Alerte(
            regle="sauvegarde", cle="point", gravite=self.config.regles.sauvegarde.gravite,
            agent=echec.get("agent"),
            titre=f"Point de sauvegarde non créé ({origine})",
            detail=f"{erreur} Aucun point n'a réussi depuis : la page « Sauvegardes » donne "
                   "le détail et permet de lever un faux positif.",
        )]  # fmt: skip

    async def _approbations(self, instant: datetime) -> list[Alerte]:
        r = self.config.regles.approbation
        try:
            demandes = await self._sondes.approbations_en_attente()
        except Exception as exc:
            signaler("alertes.sonde", sonde="approbations", statut=StatutEvenement.ERREUR,
                     erreur=str(exc))  # fmt: skip
            return []
        alertes = []
        for d in demandes:
            if d.cree_le is None or instant - d.cree_le < timedelta(minutes=r.delai_minutes):
                continue
            attente = round((instant - d.cree_le).total_seconds() / 60)
            alertes.append(Alerte(
                regle="approbation", cle=d.id, gravite=r.gravite, agent=d.agent,
                titre=f"Approbation en attente depuis {attente} min ({d.agent})",
                detail=f"Demande {d.id} : {d.outil or d.nature.value} pour la carte "
                       f"« {d.titre_carte or d.carte} ».",
            ))  # fmt: skip
        return alertes

    # --- Envoi ----------------------------------------------------------------------------

    async def _envoyer_dues(self, instant: datetime) -> None:
        if self._envoyer is None:
            return
        silence = en_silence(self.config, instant)
        for alerte in await self.registre.actives():
            regle = self.config.regles.regle(alerte.regle)
            if regle.canaux == [] or alerte.acquittee_le is not None:
                continue
            critique = alerte.gravite is GraviteAlerte.CRITIQUE
            if silence and not (critique and self.config.critiques_pendant_silence):
                continue
            rappel = alerte.notifiee_le is not None
            if rappel:
                if regle.rappel_minutes is None:
                    continue
                assert alerte.notifiee_le is not None
                if instant - alerte.notifiee_le < timedelta(minutes=regle.rappel_minutes):
                    continue
            try:
                envoyee = await self._envoyer(texte_alerte(alerte, rappel), regle.canaux)
            except Exception as exc:
                envoyee = False
                signaler("alertes.envoi", statut=StatutEvenement.ERREUR, erreur=str(exc))
            if envoyee:
                await self.registre.marquer_notifiee(alerte.id, instant)

    async def acquitter(self, id_alerte: str) -> Alerte:
        """Le propriétaire a vu l'alerte : plus de rappel ; une ponctuelle se résout."""
        instant = self._horloge()
        alerte = await self.registre.acquitter(id_alerte, instant)
        if alerte.regle in REGLES_PONCTUELLES and alerte.active:
            alerte = await self.registre.resoudre(id_alerte, instant)
        return alerte

    # --- Exécution ------------------------------------------------------------------------

    def reveiller(self) -> None:
        if self._reveil is not None:
            self._reveil.set()

    async def executer(self, arret: asyncio.Event) -> None:
        self._reveil = asyncio.Event()
        while not arret.is_set():
            try:
                await self.verifier()
            except Exception as exc:  # une règle en panne ne doit pas arrêter le superviseur
                signaler("alertes.verification", statut=StatutEvenement.ERREUR, erreur=str(exc))
            self._reveil.clear()
            attente_arret = asyncio.ensure_future(arret.wait())
            attente_reveil = asyncio.ensure_future(self._reveil.wait())
            with contextlib.suppress(TimeoutError):
                await asyncio.wait(
                    {attente_arret, attente_reveil},
                    timeout=self.config.periode_s,
                    return_when="FIRST_COMPLETED",
                )
            attente_arret.cancel()
            attente_reveil.cancel()
