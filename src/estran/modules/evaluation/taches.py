"""Jeu de tâches de référence de l'agent complet (EF-QUA-06, ADR 0051).

Chaque tâche est une carte du kanban, avec ses fichiers de départ dans le dossier de
travail du projet et des vérifications objectives du résultat ::

    tolerances: {qualite: 0.0, cout: 0.25, latence: 0.5}
    taches:
      - nom: corriger-port
        titre: Corriger le port de l'API
        description: Dans config.yaml, remplace le port 8000 par 8765.
        criteres: [Le port vaut 8765]
        niveau: leger                     # facultatif : sinon le routeur décide
        fichiers: {config.yaml: "port: 8000\\n"}
        verifications:
          - fichier: config.yaml
            contient: ["8765"]
            absent: ["8000"]
          - reponse: true                 # la réponse finale de l'agent
            contient: ["8765"]
          - cartes_min: 1                 # cartes créées dans le projet par l'agent
        simulation:                       # réponses de l'exécutant en mode simulé
          - outils: [{nom: lire_fichier, arguments: {chemin: config.yaml}}]
          - outils: [{nom: ecrire_fichier, arguments: {chemin: config.yaml, contenu: …}}]
          - texte: Port passé à 8765.

Chaque tâche tourne dans une installation neuve, avec l'agent assemblé comme en production
(:func:`~estran.modules.superviseur.agent.assembler` : routage, politique, contrôleur,
validation, curation, budgets). On mesure la **qualité** (part des vérifications réussies,
et tâche réussie si toutes passent et la carte est terminée), le **coût** et les **tokens**
des reçus, et la **latence** de bout en bout.

Deux modes :

- **simulé** (par défaut, gratuit, dans la CI) : les fournisseurs sont remplacés par
  :class:`FournisseurSimule`, qui rejoue le script de l'exécutant et répond aux autres
  rôles (classement, contrôle, validation, curateur). Les tokens sont estimés et le coût
  calculé aux prix du registre : un changement de consignes, d'outils ou de module se voit
  dans le coût et dans la qualité, sans clé ni dépense ;
- **réel** : les modèles configurés, avec les clés du coffre ; à lancer par le propriétaire
  à chaque changement de modèle, de consignes ou de module.

L'**empreinte** du rapport (configuration des modèles, consignes, code) dit ce qui a changé
depuis la référence ; :func:`comparer` signale les régressions au-delà des tolérances.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import statistics
import tempfile
import time
import unicodedata
from collections.abc import AsyncIterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

import estran
from estran.core.appel_modeles import FabriqueFournisseur
from estran.core.compaction import estimer_messages
from estran.core.registre_modeles import EntreeModele
from estran.interfaces.modeles import FournisseurModele
from estran.interfaces.types import (
    Carte,
    EtatCarte,
    MessageModele,
    NatureDemande,
    ReponseApprobation,
    ReponseModele,
)

__all__ = [
    "Ecart",
    "EtapeSimulee",
    "FournisseurSimule",
    "JeuTaches",
    "RapportTaches",
    "ResultatTache",
    "Simulation",
    "TacheReference",
    "Tolerances",
    "Verification",
    "charger_jeu_taches",
    "comparer",
    "empreinte",
    "evaluer_taches",
]

AGENT = "evaluation"
FICHIERS_CONFIG = (
    "modeles.yaml", "roles.yaml", "routage.yaml", "politique.yaml", "budgets.yaml",
    "outils.yaml",
)  # fmt: skip
ETATS_FINAUX = {EtatCarte.TERMINE, EtatCarte.BLOQUE, EtatCarte.ANNULE,
                EtatCarte.EN_ATTENTE_APPROBATION}  # fmt: skip


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AppelSimule(_Strict):
    nom: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class EtapeSimulee(_Strict):
    """Une réponse de l'exécutant simulé : des appels d'outils, ou un texte final."""

    outils: list[AppelSimule] = Field(default_factory=list)
    texte: str = ""


class Verification(_Strict):
    """Un contrôle objectif du résultat : un fichier, la réponse finale ou les cartes."""

    #: Chemin relatif au dossier de travail du projet.
    fichier: str | None = None
    #: Vérifier la réponse finale de l'agent.
    reponse: bool = False
    #: Nombre minimal de cartes créées dans le projet par l'agent.
    cartes_min: int | None = Field(default=None, ge=1)
    #: Textes attendus (casse et accents ignorés).
    contient: list[str] = Field(default_factory=list)
    #: Textes interdits (casse et accents ignorés).
    absent: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _une_cible(self) -> Verification:
        cibles = [self.fichier is not None, self.reponse, self.cartes_min is not None]
        if sum(cibles) != 1:
            raise ValueError("une vérification porte sur un fichier, la réponse ou les cartes")
        return self

    def decrire(self) -> str:
        if self.cartes_min is not None:
            return f"au moins {self.cartes_min} carte(s) créée(s)"
        cible = f"fichier {self.fichier}" if self.fichier is not None else "réponse"
        details = [f"contient {t!r}" for t in self.contient]
        details += [f"sans {t!r}" for t in self.absent]
        return f"{cible} : {', '.join(details) or 'présent'}"


class TacheReference(_Strict):
    nom: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    titre: str
    description: str = ""
    criteres: list[str] = Field(default_factory=list)
    niveau: str | None = None
    projet: str = "reference"
    fichiers: dict[str, str] = Field(default_factory=dict)
    verifications: list[Verification] = Field(min_length=1)
    simulation: list[EtapeSimulee] = Field(default_factory=list)


class Tolerances(_Strict):
    """Écarts admis avant de parler de régression."""

    #: Baisse de qualité (part des vérifications réussies) admise par tâche.
    qualite: float = Field(default=0.0, ge=0, le=1)
    #: Hausse relative du coût admise (0.25 : +25 %).
    cout: float = Field(default=0.25, ge=0)
    #: Hausse relative de la latence admise, au-delà d'une seconde d'écart.
    latence: float = Field(default=0.5, ge=0)


class JeuTaches(_Strict):
    tolerances: Tolerances = Field(default_factory=Tolerances)
    #: Durée maximale d'une tâche, en secondes.
    delai_s: float = Field(default=600, gt=0)
    taches: list[TacheReference] = Field(min_length=1)

    @model_validator(mode="after")
    def _noms_uniques(self) -> JeuTaches:
        noms = [t.nom for t in self.taches]
        if len(noms) != len(set(noms)):
            raise ValueError("deux tâches portent le même nom")
        return self


def charger_jeu_taches(chemin: Path) -> JeuTaches:
    return JeuTaches.model_validate(yaml.safe_load(chemin.read_text(encoding="utf-8")))


# Mode simulé ------------------------------------------------------------------------------


@dataclass
class Simulation:
    """Script de la tâche en cours, partagé par les fournisseurs simulés."""

    etapes: list[EtapeSimulee] = field(default_factory=list)
    niveau: str = "standard"
    position: int = 0

    def suivante(self) -> EtapeSimulee:
        if self.position >= len(self.etapes):
            return EtapeSimulee(texte="Travail terminé.")
        etape = self.etapes[self.position]
        self.position += 1
        return etape


class FournisseurSimule:
    """Fournisseur sans réseau : rejoue l'exécutant, répond aux rôles annexes.

    Le rôle se reconnaît aux consignes système. Les tokens sont estimés comme pour un
    modèle sans tokenizer, et le coût suit les prix du registre.
    """

    def __init__(self, entree: EntreeModele, simulation: Simulation) -> None:
        self.entree = entree
        self.simulation = simulation

    def _repondre(self, messages: Sequence[MessageModele]) -> tuple[str, list[dict[str, Any]]]:
        premier = messages[0].contenu if messages and messages[0].role == "system" else ""
        systeme = premier if isinstance(premier, str) else ""
        if systeme.startswith("Tu valides"):
            return json.dumps({"valide": True, "score": 1.0, "motif": "Simulé."}), []
        if systeme.startswith("Tu classes"):
            verdict = {"niveau": self.simulation.niveau, "confiance": 0.9, "motif": "Simulé."}
            return json.dumps(verdict), []
        if systeme.startswith("Tu es le contrôleur"):
            return json.dumps({"avis": "conforme", "motif": "Simulé."}), []
        if systeme.startswith("Tu es le curateur"):
            return "[]", []
        etape = self.simulation.suivante()
        appels = [
            {"id": f"sim-{self.simulation.position}-{i}", "nom": a.nom, "arguments": a.arguments}
            for i, a in enumerate(etape.outils)
        ]
        return etape.texte, appels

    async def generer(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> ReponseModele:
        contenu, appels = self._repondre(messages)
        entree = estimer_messages(messages)
        sortie = max(1, (len(contenu) + len(json.dumps(appels))) // 3)
        return ReponseModele(
            contenu=contenu, appels_outils=appels, tokens_entree=entree, tokens_sortie=sortie,
            cout=self.estimer_cout(entree, sortie),
        )  # fmt: skip

    async def generer_en_flux(
        self,
        messages: Sequence[MessageModele],
        outils: Sequence[dict[str, Any]] = (),
        parametres: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        yield (await self.generer(messages, outils, parametres)).contenu

    async def compter_tokens(self, messages: Sequence[MessageModele]) -> int:
        return estimer_messages(messages)

    def capacites(self) -> set[str]:
        return {c.value for c in self.entree.capacites}

    def estimer_cout(self, tokens_entree: int, tokens_sortie: int) -> float:
        return self.entree.estimer_cout(tokens_entree, tokens_sortie)


# Empreinte --------------------------------------------------------------------------------


def _hacher(*morceaux: str | bytes) -> str:
    h = hashlib.sha256()
    for m in morceaux:
        h.update(m.encode("utf-8") if isinstance(m, str) else m)
        h.update(b"\0")
    return h.hexdigest()[:16]


def _consignes() -> dict[str, str]:
    from estran.core import boucle, compaction, curation, politique, proactif, routage

    return {
        "execution": boucle.CONSIGNES_PAR_DEFAUT,
        "validation": boucle.CONSIGNES_VALIDATION,
        "classement": routage.CONSIGNES_CLASSEMENT,
        "controle": politique.CONSIGNES_CONTROLE,
        "curateur": curation.CONSIGNES_CURATEUR,
        "compaction": compaction.CONSIGNES_COMPACTION,
        "proactif": proactif.CONSIGNES_PROACTIF,
    }


def empreinte(dossier_config: Path) -> dict[str, Any]:
    """Ce qui fait varier les résultats : configuration des modèles, consignes, code."""
    paquet = Path(estran.__file__).parent
    sources = sorted(p for p in paquet.rglob("*.py") if "__pycache__" not in p.parts)
    config = {
        nom: _hacher((dossier_config / nom).read_bytes())
        for nom in FICHIERS_CONFIG
        if (dossier_config / nom).is_file()
    }
    code = _hacher(*(p.relative_to(paquet).as_posix().encode() + p.read_bytes() for p in sources))
    return {
        "version": estran.__version__,
        "config": config,
        "consignes": {nom: _hacher(texte) for nom, texte in _consignes().items()},
        "code": code,
    }


# Exécution --------------------------------------------------------------------------------


@dataclass
class ResultatTache:
    nom: str
    reussie: bool
    #: Part des vérifications réussies.
    qualite: float
    etat: str
    cout: float = 0.0
    tokens_entree: int = 0
    tokens_sortie: int = 0
    duree_s: float = 0.0
    tours: int = 0
    niveau: str | None = None
    modeles: list[str] = field(default_factory=list)
    #: Validations humaines demandées (niveau à validation humaine), accordées d'office :
    #: on mesure le travail de l'agent, pas la réponse du propriétaire.
    validations_humaines: int = 0
    verifications: list[dict[str, Any]] = field(default_factory=list)
    erreur: str = ""


@dataclass
class RapportTaches:
    mode: str
    empreinte: dict[str, Any]
    date: str
    taches: list[ResultatTache]

    @property
    def qualite(self) -> float:
        return statistics.fmean(t.qualite for t in self.taches) if self.taches else 0.0

    @property
    def reussite(self) -> float:
        return sum(t.reussie for t in self.taches) / len(self.taches) if self.taches else 0.0

    @property
    def cout(self) -> float:
        return sum(t.cout for t in self.taches)

    @property
    def latence_mediane_s(self) -> float:
        return statistics.median(t.duree_s for t in self.taches) if self.taches else 0.0

    def vers_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode, "date": self.date, "empreinte": self.empreinte,
            "totaux": {"qualite": round(self.qualite, 4), "reussite": round(self.reussite, 4),
                       "cout": round(self.cout, 6),
                       "latence_mediane_s": round(self.latence_mediane_s, 3)},
            "taches": [asdict(t) for t in self.taches],
        }  # fmt: skip

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> RapportTaches:
        return cls(
            mode=donnees["mode"], empreinte=donnees.get("empreinte", {}),
            date=donnees.get("date", ""),
            taches=[ResultatTache(**t) for t in donnees["taches"]],
        )  # fmt: skip


def _normaliser(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte.casefold())
    return "".join(c for c in decompose if not unicodedata.combining(c))


def _verifier(v: Verification, travail: Path, reponse: str, cartes: int) -> tuple[bool, str]:
    if v.cartes_min is not None:
        return cartes >= v.cartes_min, f"{cartes} carte(s) créée(s)"
    if v.fichier is not None:
        chemin = (travail / v.fichier).resolve()
        if not chemin.is_relative_to(travail.resolve()) or not chemin.is_file():
            return False, "fichier absent"
        texte = chemin.read_text(encoding="utf-8", errors="replace")
    else:
        texte = reponse
    norme = _normaliser(texte)
    manquants = [t for t in v.contient if _normaliser(t) not in norme]
    interdits = [t for t in v.absent if _normaliser(t) in norme]
    if manquants or interdits:
        return False, "; ".join(
            [f"manque {t!r}" for t in manquants] + [f"contient {t!r}" for t in interdits]
        )
    return True, "ok"


async def _executer_tache(
    tache: TacheReference,
    racine: Path,
    dossier_config: Path,
    fabrique: FabriqueFournisseur | None,
    simulation: Simulation | None,
    delai_s: float,
) -> ResultatTache:
    from estran.core.budgets import charger_budgets
    from estran.core.config import ConfigEstran
    from estran.core.outils import charger_config_outils
    from estran.core.politique import charger_politique
    from estran.core.registre_modeles import charger_config_modeles
    from estran.core.routage import charger_routage
    from estran.modules.controle.sqlite import RegistreApprobationsSQLite
    from estran.modules.superviseur.agent import assembler
    from estran.persistance import DossierDonnees, initialiser

    dossier = DossierDonnees(racine)
    initialiser(dossier, [AGENT])
    modeles = charger_config_modeles(dossier_config / "modeles.yaml",
                                     dossier_config / "roles.yaml")  # fmt: skip
    if simulation is not None:
        simulation.etapes = list(tache.simulation)
        simulation.position = 0
        simulation.niveau = tache.niveau or modeles.roles.ordre_niveaux[0]

    def lire[T](nom: str, chargeur: Any) -> T | None:
        chemin = dossier_config / nom
        return chargeur(chemin) if chemin.is_file() else None

    assemble = assembler(
        AGENT, dossier, ConfigEstran(dossier_donnees=racine), modeles,
        config_politique=lire("politique.yaml", charger_politique),
        config_budgets=lire("budgets.yaml", charger_budgets),
        config_routage=lire("routage.yaml", charger_routage),
        config_outils=lire("outils.yaml", charger_config_outils),
        bacs_disponibles=["restreint"], fabrique=fabrique,
    )  # fmt: skip
    travail = dossier.dossier_agent(AGENT) / "travail" / tache.projet
    for chemin, contenu in tache.fichiers.items():
        cible = travail / chemin
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(contenu, encoding="utf-8")
    resultat = ResultatTache(nom=tache.nom, reussie=False, qualite=0.0, etat="")
    reponse = ""
    debut = time.monotonic()
    approbations = RegistreApprobationsSQLite(dossier.commun_db)
    try:
        kanban = assemble.kanban
        assert kanban is not None
        id_carte = await kanban.creer(Carte(
            projet=tache.projet, titre=tache.titre, description=tache.description,
            criteres=tache.criteres, niveau=tache.niveau,
        ))  # fmt: skip

        async def derouler() -> None:
            nonlocal reponse
            for _ in range(5):
                fin = await assemble.boucle.executer_une_carte(tache.projet)
                if fin is None:
                    return
                if fin.recu is not None:
                    recu = fin.recu
                    resultat.cout += recu.cout
                    resultat.tokens_entree += recu.tokens_entree
                    resultat.tokens_sortie += recu.tokens_sortie
                    resultat.tours += recu.tours
                    resultat.niveau = recu.niveau
                    resultat.modeles = sorted({*resultat.modeles, *recu.modeles})
                point = await assemble.boucle._journal.dernier_point(fin.boucle)
                if point is not None:
                    reponse = str(point.contexte.get("resultat") or reponse)
                if fin.motif and not fin.recu:
                    resultat.erreur = fin.motif
                etat = (await kanban.lire(id_carte)).etat
                if etat is EtatCarte.EN_ATTENTE_APPROBATION and await valider_d_office():
                    continue
                if etat in ETATS_FINAUX:
                    return

        async def valider_d_office() -> bool:
            """Accorde une validation humaine en attente sur la carte, comme l'interface."""
            demandes = [
                d for d in await approbations.en_attente(AGENT)
                if d.carte == id_carte and d.nature is NatureDemande.VALIDATION_HUMAINE
            ]  # fmt: skip
            for d in demandes:
                await approbations.repondre(d.id, ReponseApprobation.APPROUVEE,
                                            auteur="evaluation", canal="evaluation")  # fmt: skip
                resultat.validations_humaines += 1
            if demandes:
                motif = "Validation accordée par l'évaluation."
                await kanban.transitionner(id_carte, EtatCarte.EN_COURS, motif=motif)
            return bool(demandes)

        await asyncio.wait_for(derouler(), delai_s)
        carte = await kanban.lire(id_carte)
        resultat.etat = carte.etat.value
        if carte.etat is EtatCarte.TERMINE:
            resultat.erreur = ""
        elif carte.motif:
            resultat.erreur = resultat.erreur or carte.motif
        creees = [c for c in await kanban.lister(projet=tache.projet) if c.id != id_carte]
    except TimeoutError:
        resultat.erreur = f"délai de {delai_s:g} s dépassé"
        creees = []
    except Exception as exc:  # une tâche en échec ne casse pas le jeu
        resultat.erreur = f"{type(exc).__name__} : {exc}"
        creees = []
    finally:
        resultat.duree_s = round(time.monotonic() - debut, 3)
        assemble.fermer()
        approbations.fermer()
    succes = 0
    for v in tache.verifications:
        ok, detail = _verifier(v, travail, reponse, len(creees))
        succes += ok
        resultat.verifications.append({"description": v.decrire(), "ok": ok, "detail": detail})
    resultat.qualite = round(succes / len(tache.verifications), 4)
    resultat.reussie = succes == len(tache.verifications) and resultat.etat == "termine"
    resultat.cout = round(resultat.cout, 6)
    return resultat


async def evaluer_taches(
    jeu: JeuTaches,
    dossier_config: Path,
    *,
    reel: bool = False,
    seulement: Sequence[str] = (),
    fabrique: FabriqueFournisseur | None = None,
) -> RapportTaches:
    """Rejoue le jeu ; chaque tâche dans une installation neuve, effacée ensuite.

    ``reel`` : modèles configurés (clés du coffre) ; sinon :class:`FournisseurSimule`.
    ``fabrique`` remplace les deux (tests).
    """
    simulation: Simulation | None = None
    if fabrique is None and not reel:
        simulation = Simulation()
        partagee = simulation

        def simulee(entree: EntreeModele) -> FournisseurModele:
            return FournisseurSimule(entree, partagee)

        fabrique = simulee
    taches = [t for t in jeu.taches if not seulement or t.nom in seulement]
    resultats = []
    for tache in taches:
        with tempfile.TemporaryDirectory(prefix="estran-tache-") as tmp:
            resultats.append(await _executer_tache(
                tache, Path(tmp), dossier_config, fabrique, simulation, jeu.delai_s
            ))  # fmt: skip
    return RapportTaches(
        mode="reel" if reel else "simule", empreinte=empreinte(dossier_config),
        date=datetime.now(UTC).isoformat(timespec="seconds"), taches=resultats,
    )  # fmt: skip


# Comparaison ------------------------------------------------------------------------------


@dataclass
class Ecart:
    tache: str
    mesure: str
    avant: float
    apres: float
    regression: bool


def _changements(avant: dict[str, Any], apres: dict[str, Any], prefixe: str = "") -> list[str]:
    noms = []
    for cle in sorted(set(avant) | set(apres)):
        a, b = avant.get(cle), apres.get(cle)
        if isinstance(a, dict) and isinstance(b, dict):
            noms += _changements(a, b, f"{prefixe}{cle}.")
        elif a != b:
            noms.append(f"{prefixe}{cle}")
    return noms


def comparer(
    reference: RapportTaches, rapport: RapportTaches, tolerances: Tolerances
) -> tuple[list[str], list[Ecart]]:
    """Ce qui a changé dans l'empreinte, et les écarts de qualité, coût et latence par tâche.

    Une tâche absente de la référence n'est pas comparée ; une tâche disparue est signalée
    comme une régression de qualité.
    """
    changements = _changements(reference.empreinte, rapport.empreinte)
    avant = {t.nom: t for t in reference.taches}
    ecarts: list[Ecart] = []
    for t in rapport.taches:
        r = avant.pop(t.nom, None)
        if r is None:
            continue
        ecarts.append(Ecart(t.nom, "qualite", r.qualite, t.qualite,
                            t.qualite < r.qualite - tolerances.qualite - 1e-9))  # fmt: skip
        hausse = t.cout > r.cout * (1 + tolerances.cout) + 1e-6
        ecarts.append(Ecart(t.nom, "cout", r.cout, t.cout, hausse))
        lent = t.duree_s > r.duree_s * (1 + tolerances.latence) and t.duree_s - r.duree_s > 1
        ecarts.append(Ecart(t.nom, "latence_s", r.duree_s, t.duree_s, lent))
    for nom, r in avant.items():
        ecarts.append(Ecart(nom, "qualite", r.qualite, 0.0, True))
    return changements, ecarts
