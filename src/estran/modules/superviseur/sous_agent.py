"""Processus d'un sous-agent : ``python -m estran sous-agent <parent>`` (ADR 0029).

Lancé par l'outil ``sous_agent`` d'un agent : la mission arrive en JSON sur l'entrée
standard, l'épisode repart en JSON sur la sortie standard (une ligne), puis le processus
s'arrête. Le contexte vit dans ``agents/<parent>/sous-agents/<mission>/`` (kanban et journal
temporaires), effacé à la fin quelle que soit l'issue (EF-COO-02).

Le sous-agent agit sous le nom de son parent (mêmes règles de politique, mêmes dossiers de
travail, même RAG en lecture ; sur un dépôt git, un arbre éphémère à lui, ADR 0094) mais
avec un profil réduit : les outils de la mission, aucun outil de coordination ni de
mémoire, aucune attente d'approbation (ET-BUS-08). Sa
consommation est rattachée à la carte du parent et payée par le payeur de la mission.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from estran.core.appel_modeles import AppelModeles, ResultatAppel
from estran.core.boucle import BoucleAgentique, ValidateurModele
from estran.core.budgets import ConfigBudgets, GardienBudgets, GenerateurBudgete
from estran.core.compaction import CompacteurModele, Compaction, fenetre_compaction
from estran.core.config import ConfigEstran
from estran.core.evenements import bus_du_processus, definir_bus, instrumenter
from estran.core.multi_agents import ConfigAgents
from estran.core.outils import ConfigOutils
from estran.core.politique import ConfigPolitique, ControleurIndependant, PolitiqueConfigurable
from estran.core.registre_modeles import ConfigModeles, Fournisseur
from estran.core.ressources import CPU, EMBEDDING, MODELE_LOCAL
from estran.core.sous_agents import (
    Episode,
    Mission,
    PolitiqueSousAgent,
    StatutEpisode,
    restreindre_outils,
)
from estran.interfaces.erreurs import ErreurConfiguration
from estran.interfaces.modeles import Compacteur
from estran.interfaces.outils import BacASable
from estran.interfaces.stockage import JournalBoucle, Kanban, RegistreConsommation
from estran.interfaces.types import Carte, EtatCarte, MessageModele, Recu, StatutBoucle
from estran.modules.bac_a_sable import creer_bac_a_sable
from estran.modules.controle import RegistreConsommationSQLite
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.modeles.passerelle import fabrique_modeles
from estran.modules.outils import MissionSousAgent, RessourcesOutils, construire_catalogue
from estran.modules.outils.git import cloturer_arbres_git, nettoyer_arbres_mission
from estran.modules.plateforme import detecter_systeme
from estran.modules.ressources import FileRessourcesSQLite
from estran.persistance import DossierDonnees
from estran.persistance.migration import Base, migrer

#: Marge laissée au processus enfant après le délai de la mission avant de l'arrêter.
MARGE_ARRET_S = 30.0
#: Attente entre deux tentatives quand les modèles sont indisponibles.
PAUSE_REPRISE_S = 2.0
PROJET_SOUS_AGENT = "sous-agents"


def dossier_mission(dossier: DossierDonnees, parent: str, mission: str) -> Path:
    return dossier.dossier_agent(parent) / "sous-agents" / mission


class _GenerateurCompte(GenerateurBudgete):
    """Compte tout ce que dépense le sous-agent, validation et contrôle compris."""

    cout = 0.0
    tokens_entree = 0
    tokens_sortie = 0

    async def _compter(self, appel: ResultatAppel) -> ResultatAppel:
        resultat = await super()._compter(appel)
        self.cout += appel.reponse.cout
        self.tokens_entree += appel.reponse.tokens_entree
        self.tokens_sortie += appel.reponse.tokens_sortie
        return resultat


@dataclass
class _Capture:
    """Coordination du sous-agent : recueille les reçus et le résultat de sa carte."""

    recus: list[Recu] = field(default_factory=list)
    resultat: str = ""

    async def delegations(self, carte: str) -> list[dict[str, Any]]:
        return []

    async def apres_cloture(self, carte: Carte, recu: Recu, resultat: str) -> None:
        self.recus.append(recu)
        if resultat:
            self.resultat = resultat


async def executer_mission(
    mission: Mission,
    dossier: DossierDonnees,
    config: ConfigEstran,
    config_modeles: ConfigModeles,
    config_politique: ConfigPolitique,
    config_budgets: ConfigBudgets,
    config_outils: ConfigOutils,
    *,
    fournisseur: Callable[..., Any] | None = None,
    horloge: Callable[[], float] = time.monotonic,
    config_agents: ConfigAgents | None = None,
) -> Episode:
    """Traite la mission dans un contexte neuf, rend l'épisode et efface ce contexte."""
    debut = horloge()
    ici = dossier_mission(dossier, mission.parent, mission.id)
    if ici.exists():
        raise ErreurConfiguration(f"Mission {mission.id} déjà lancée.")
    ici.mkdir(parents=True)
    a_fermer: list[Callable[[], None]] = []
    # Arbres git éphémères du sous-agent (ADR 0094), résumés puis supprimés à la fin.
    espace_git: list[RessourcesOutils] = []
    try:
        base = ici / "agent.db"
        migrer(base, Base.AGENT)
        kanban_reel = KanbanSQLite(base)
        journal_reel = JournalBoucleSQLite(base, dossier.objets)
        consommation = RegistreConsommationSQLite(dossier.commun_db)
        a_fermer += [kanban_reel.fermer, journal_reel.fermer, consommation.fermer]
        appel = AppelModeles(config_modeles, fournisseur or fabrique_modeles())
        # Mêmes files de ressources partagées que le parent, sous son nom (ADR 0040).
        files = FileRessourcesSQLite(dossier.commun_db, lambda: config_agents or ConfigAgents())
        a_fermer.append(files.fermer)
        appel.tour = lambda entree: (
            files.utiliser(MODELE_LOCAL, mission.parent)
            if entree.fournisseur is Fournisseur.COMPATIBLE_OPENAI
            else None
        )
        # Pas de confirmation de démarrage : la mission est déjà plafonnée par le parent.
        budgets = GardienBudgets(
            config_budgets.model_copy(update={"confirmation_au_dela": None}),
            instrumenter(consommation, RegistreConsommation),
        )
        generateur = _GenerateurCompte(
            appel, budgets, mission.parent, imputation=lambda _c: mission.payeur,
            carte_imputee=mission.carte_parent,
        )  # fmt: skip
        systeme = detecter_systeme()
        dossier_parent = dossier.dossier_agent(mission.parent)
        bac = creer_bac_a_sable(config_outils.bac_a_sable, dossier_parent, systeme, None)
        from estran.modules.superviseur.agent import _source_rag, profil_modele

        source_rag = _source_rag(
            dossier, mission.parent, lambda: files.utiliser(EMBEDDING, mission.parent)
        )
        moteur_rag: list[Any] = []

        def ouvrir_rag() -> Any:
            assert source_rag is not None
            if not moteur_rag:
                moteur_rag.append(source_rag())
            return moteur_rag[0]

        if source_rag is not None:
            a_fermer.append(lambda: moteur_rag[0].base.fermer() if moteur_rag else None)

        ressources = RessourcesOutils(
            agent=mission.parent, dossier_agent=dossier_parent, config=lambda: config_outils,
            systeme=systeme, bac=instrumenter(bac, BacASable),
            rag=ouvrir_rag if source_rag is not None else None,
            file_cpu=lambda: files.utiliser(CPU, mission.parent),
            sous_agent=MissionSousAgent(mission.id, mission.projet),
        )  # fmt: skip
        espace_git.append(ressources)
        catalogue = construire_catalogue(ressources)
        outils_catalogue = catalogue.outils()
        noms, _refuses = restreindre_outils(
            [o.decrire()["nom"] for o in outils_catalogue], mission.outils
        )
        politique = PolitiqueSousAgent(
            PolitiqueConfigurable(
                config_politique, ControleurIndependant(generateur, mission.parent)
            ),
            noms,
        )
        archives_locales: dict[str, str] = {}

        async def archiver_local(texte: str, _regles: dict[str, Any]) -> str | None:
            ref = f"sa-{len(archives_locales) + 1}"
            archives_locales[ref] = texte
            return ref

        async def compter(
            messages: Sequence[MessageModele], ctx: dict[str, Any]
        ) -> tuple[int, int]:
            niveau = str(ctx.get("niveau") or mission.niveau or "standard")
            return await appel.compter_pour_niveau(niveau, messages, mission.parent)

        compaction = Compaction(
            instrumenter(
                CompacteurModele(
                    generateur,
                    archiver_local,
                    agent=mission.parent,
                    fenetre=fenetre_compaction(appel, mission.parent),
                ),
                Compacteur,
            ),
            archiver_local,
            config.compaction,
            compteur=compter,
        )
        capture = _Capture()
        kanban = instrumenter(kanban_reel, Kanban)
        boucle = BoucleAgentique(
            agent=mission.parent,
            kanban=kanban,
            journal=instrumenter(journal_reel, JournalBoucle),
            generateur=generateur,
            validateur=ValidateurModele(generateur, mission.parent),
            outils=[o for o in outils_catalogue if o.decrire()["nom"] in set(noms)],
            config=config.boucle,
            compaction=compaction,
            politique=politique,
            budgets=budgets,
            coordination=capture,
            profil_modele=lambda niveau, force: profil_modele(
                appel.config, mission.parent, niveau, force
            ),
        )
        id_carte = await kanban.creer(
            Carte(
                projet=mission.projet or PROJET_SOUS_AGENT, titre=mission.titre,
                description=mission.consignes, criteres=mission.criteres,
                niveau=mission.niveau, budget=mission.plafond_cout, auteur=mission.parent,
            )
        )  # fmt: skip
        statut, motif = await _derouler(boucle, kanban, id_carte, mission, debut, horloge)
        episode = _episode(mission, capture, statut, motif, noms, horloge() - debut)
        return await _cloturer_git(
            espace_git,
            episode.model_copy(
                update={
                    "cout": generateur.cout, "tokens_entree": generateur.tokens_entree,
                    "tokens_sortie": generateur.tokens_sortie,
                }
            ),
        )  # fmt: skip
    except Exception as exc:  # l'épisode rend toujours la main au parent
        return await _cloturer_git(
            espace_git,
            Episode(
                mission=mission.id, statut=StatutEpisode.ECHEC,
                motif=f"{type(exc).__name__} : {exc}", duree_s=horloge() - debut,
            ),
        )  # fmt: skip
    finally:
        for fermer in reversed(a_fermer):
            with contextlib.suppress(Exception):
                fermer()
        shutil.rmtree(ici, ignore_errors=True)


async def _cloturer_git(espace: list[RessourcesOutils], episode: Episode) -> Episode:
    """Rend le résumé des arbres git du sous-agent après les avoir supprimés."""
    if not espace:
        return episode
    try:
        resumes = await cloturer_arbres_git(espace[0])
    except Exception as exc:
        mission = espace[0].sous_agent
        if mission is not None:
            nettoyer_arbres_mission(espace[0].dossier_agent, mission.id)
        resumes = [{"erreur": f"Nettoyage git : {exc}"}]
    return episode.model_copy(update={"git": resumes}) if resumes else episode


async def _derouler(
    boucle: BoucleAgentique,
    kanban: Kanban,
    id_carte: str,
    mission: Mission,
    debut: float,
    horloge: Callable[[], float],
) -> tuple[StatutEpisode, str]:
    motif = ""
    while horloge() - debut < mission.delai_s:
        resultat = await boucle.executer_une_carte()
        carte = await kanban.lire(id_carte)
        if carte.etat is EtatCarte.TERMINE:
            return StatutEpisode.REUSSI, ""
        if carte.etat in (EtatCarte.BLOQUE, EtatCarte.ANNULE):
            return StatutEpisode.BLOQUE, carte.motif or (resultat.motif if resultat else "")
        if resultat is None:
            return StatutEpisode.BLOQUE, "Plafond de budget atteint ou carte inéligible."
        motif = resultat.motif
        if resultat.statut is StatutBoucle.SUSPENDUE:
            return StatutEpisode.BLOQUE, motif
        if resultat.statut is StatutBoucle.EN_COURS:
            await asyncio.sleep(PAUSE_REPRISE_S)
    return StatutEpisode.DELAI, motif or "Délai de la mission dépassé."


def _episode(
    mission: Mission,
    capture: _Capture,
    statut: StatutEpisode,
    motif: str,
    outils: list[str],
    duree_s: float,
) -> Episode:
    recus = capture.recus
    return Episode(
        mission=mission.id, statut=statut, motif=motif, resultat=capture.resultat,
        decisions=[d for r in recus for d in r.decisions],
        actions=[a for r in recus for a in r.actions],
        tours=sum(r.tours for r in recus), duree_s=duree_s, outils=outils,
    )  # fmt: skip


def executer_sous_agent(
    parent: str,
    dossier: DossierDonnees,
    config: ConfigEstran,
    fichiers: Any,
) -> int:
    """Point d'entrée du processus : mission sur l'entrée standard, épisode en sortie."""
    flux_sortie = sys.stdout
    sys.stdout = sys.stderr  # seul l'épisode va sur la sortie standard
    ancien_bus = definir_bus(bus_du_processus(config.telemetrie))
    puits = None
    try:
        mission = Mission.model_validate_json(sys.stdin.read())
        if mission.parent != parent:
            raise ErreurConfiguration("La mission ne vient pas de cet agent.")
        if config.telemetrie.actif:
            from estran.core.evenements import bus
            from estran.modules.telemetrie import PuitsSQLite

            puits = PuitsSQLite(dossier.telemetrie_db, config.telemetrie)
            bus().brancher(puits)
        episode = asyncio.run(
            executer_mission(
                mission, dossier, config, fichiers.charger_modeles(),
                fichiers.charger_politique(), fichiers.charger_budgets(),
                fichiers.charger_outils(), config_agents=fichiers.charger_agents(),
            )
        )  # fmt: skip
    except Exception as exc:
        print(f"Sous-agent de {parent} : {exc}", file=sys.stderr)
        return 1
    finally:
        if puits is not None:
            puits.fermer()
        definir_bus(ancien_bus)
    flux_sortie.write(episode.model_dump_json() + "\n")
    flux_sortie.flush()
    return 0


def commande_sous_agent(racine: Path, fichiers: Any) -> list[str]:
    """``python -m estran sous-agent`` avec les mêmes fichiers que l'agent parent."""
    return [
        sys.executable, "-m", "estran", "sous-agent",
        "--racine", str(racine.resolve()),
        "--fichier", str(fichiers.estran.resolve()),
        "--modeles", str(fichiers.modeles.resolve()),
        "--roles", str(fichiers.roles.resolve()),
        "--politique", str(fichiers.politique.resolve()),
        "--budgets", str(fichiers.budgets.resolve()),
        "--outils", str(fichiers.outils.resolve()),
        "--routage", str(fichiers.routage.resolve()),
        "--agents", str(fichiers.agents.resolve()),
    ]  # fmt: skip


class LanceurProcessus:
    """Lance chaque mission dans un processus enfant et attend son épisode (ET-BUS-08)."""

    def __init__(
        self, commande: list[str], dossier: DossierDonnees, *, marge_s: float = MARGE_ARRET_S
    ) -> None:
        self._commande = commande
        self._dossier = dossier
        self._marge_s = marge_s

    async def lancer(self, mission: Mission) -> Episode:
        debut = time.monotonic()
        try:
            processus = await asyncio.create_subprocess_exec(
                *self._commande, mission.parent,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )  # fmt: skip
        except OSError as exc:
            return self._echec(mission, f"Lancement impossible : {exc}", debut)
        try:
            sortie, erreurs = await asyncio.wait_for(
                processus.communicate(mission.model_dump_json().encode()),
                mission.delai_s + self._marge_s,
            )
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                processus.kill()
            await processus.wait()
            shutil.rmtree(
                dossier_mission(self._dossier, mission.parent, mission.id), ignore_errors=True
            )
            # Arbres git éphémères laissés par le processus arrêté (ADR 0094).
            nettoyer_arbres_mission(self._dossier.dossier_agent(mission.parent), mission.id)
            return Episode(
                mission=mission.id, statut=StatutEpisode.DELAI,
                motif="Sous-agent arrêté : délai dépassé.", duree_s=time.monotonic() - debut,
            )  # fmt: skip
        lignes = [ligne for ligne in sortie.decode("utf-8", "replace").splitlines() if ligne]
        if processus.returncode == 0 and lignes:
            try:
                return Episode.model_validate(json.loads(lignes[-1]))
            except ValueError as exc:
                return self._echec(mission, f"Épisode illisible : {exc}", debut)
        trace = erreurs.decode("utf-8", "replace").strip().splitlines()
        return self._echec(
            mission, f"Sous-agent sorti avec le code {processus.returncode}. "
            + (trace[-1] if trace else ""), debut,
        )  # fmt: skip

    @staticmethod
    def _echec(mission: Mission, motif: str, debut: float) -> Episode:
        return Episode(
            mission=mission.id, statut=StatutEpisode.ECHEC, motif=motif.strip(),
            duree_s=time.monotonic() - debut,
        )  # fmt: skip
