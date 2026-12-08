"""Processus d'un agent : ``python -m estran agent <nom>``, lancé par le superviseur.

Assemble la boucle de l'agent avec les modules par défaut (kanban et journal SQLite,
appels de modèles via LiteLLM, validateur du rôle « validation »), relie le travailleur au
superviseur par les flux standard, puis tourne jusqu'à l'ordre d'arrêt ou jusqu'à la fin
de l'entrée standard (superviseur disparu).

La sortie standard est réservée aux messages : ``sys.stdout`` est redirigé vers la sortie
d'erreur pour qu'un ``print`` égaré ne se mélange pas au protocole.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import queue
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, ClassVar

from estran.core.appel_modeles import AppelModeles
from estran.core.boucle import BoucleAgentique, ValidateurModele
from estran.core.compaction import ArchiveMemoire, CompacteurModele, Compaction
from estran.core.config import ConfigEstran
from estran.core.curation import CurateurModele, Curation
from estran.core.evenements import BusEvenements, bus, definir_bus, instrumenter
from estran.core.liaison import TypeMessage, decoder, encoder
from estran.core.memoire import InjecteurContexte, OutilRappel
from estran.core.registre_modeles import ConfigModeles, charger_config_modeles
from estran.core.travailleur import TravailleurAgent
from estran.interfaces.modeles import Compacteur, Curateur
from estran.interfaces.rag import Embedder
from estran.interfaces.stockage import Bible, JournalBoucle, JournalCuration, Kanban, Memoire
from estran.interfaces.types import Evenement, MessageModele, Niveau
from estran.modules.journal_boucle import JournalBoucleSQLite
from estran.modules.kanban import KanbanSQLite
from estran.modules.memoire import BibleSQLite, JournalCurationSQLite, MemoireSQLite
from estran.modules.modeles import FournisseurLiteLLM
from estran.persistance import DossierDonnees

#: Messages en attente d'écriture au-delà desquels les spans sont écartés (jamais les
#: battements : ils passent par un emplacement réservé).
TAILLE_FILE_SORTIE = 10_000


class SortieLiaison:
    """Écrit les messages pour le superviseur depuis un fil dédié : jamais bloquant."""

    def __init__(self, flux: IO[bytes]) -> None:
        self._flux = flux
        self._file: queue.Queue[bytes | None] = queue.Queue(maxsize=TAILLE_FILE_SORTIE)
        self._prioritaire: queue.Queue[bytes] = queue.Queue()
        self.ecartes = 0
        self._fil = threading.Thread(target=self._ecrire, name="estran-liaison", daemon=True)
        self._fil.start()

    def envoyer(self, type_: TypeMessage, **champs: Any) -> None:
        ligne = encoder(type_, **champs)
        evenement = type_ is TypeMessage.EVENEMENT
        if not evenement:
            self._prioritaire.put(ligne)
            ligne = b""  # simple réveil du fil d'écriture
        try:
            self._file.put_nowait(ligne)
        except queue.Full:
            if evenement:
                self.ecartes += 1

    def fermer(self, delai_s: float = 5.0) -> None:
        with contextlib.suppress(queue.Full):
            self._file.put(None, timeout=delai_s)
        self._fil.join(delai_s)

    def _ecrire(self) -> None:
        while True:
            ligne = self._file.get()
            try:
                while not self._prioritaire.empty():
                    self._flux.write(self._prioritaire.get_nowait())
                if ligne:
                    self._flux.write(ligne)
                self._flux.flush()
            except (OSError, ValueError):
                return  # superviseur disparu : la fin de l'entrée standard arrêtera l'agent
            if ligne is None:
                return


class PuitsLiaison:
    """Transmet la télémétrie de l'agent au superviseur, qui l'écrit dans telemetrie.db."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(self, sortie: SortieLiaison) -> None:
        self._sortie = sortie

    def recevoir(self, evenement: Evenement) -> None:
        self._sortie.envoyer(TypeMessage.EVENEMENT, evenement=evenement.model_dump(mode="json"))

    async def vider(self) -> None:
        return None


def lire_commandes(
    descripteur: int,
    boucle: asyncio.AbstractEventLoop,
    commande: Callable[[dict[str, Any]], None],
    fin: Callable[[], None],
) -> threading.Thread:
    """Lit les commandes dans un fil (portable : Windows n'a pas de lecture asynchrone de
    l'entrée standard) et les remet à la boucle d'événements.

    Lecture brute du descripteur (``os.read``) : un fil resté bloqué sur un ``sys.stdin``
    tamponné empêcherait l'interpréteur de se terminer proprement.
    """

    def remettre(ligne: bytes) -> None:
        message = decoder(ligne)
        if message is not None:
            boucle.call_soon_threadsafe(commande, message)

    def lire() -> None:
        reste = b""
        try:
            while bloc := os.read(descripteur, 65536):
                *lignes, reste = (reste + bloc).split(b"\n")
                for ligne in lignes:
                    remettre(ligne)
        except (OSError, RuntimeError):
            pass
        with contextlib.suppress(RuntimeError):  # boucle déjà fermée
            if reste:
                remettre(reste)
            boucle.call_soon_threadsafe(fin)

    fil = threading.Thread(target=lire, name="estran-commandes", daemon=True)
    fil.start()
    return fil


@dataclass
class FichiersConfig:
    estran: Path
    modeles: Path
    roles: Path

    def charger_modeles(self) -> ConfigModeles:
        return charger_config_modeles(self.modeles, self.roles)


@dataclass
class AgentAssemble:
    """La boucle d'un agent et ce qu'il faut fermer à la fin."""

    boucle: BoucleAgentique
    appel: AppelModeles
    a_fermer: list[Callable[[], None]] = field(default_factory=list)

    def fermer(self) -> None:
        for f in reversed(self.a_fermer):
            with contextlib.suppress(Exception):
                f()


def assembler(
    agent: str, dossier: DossierDonnees, config: ConfigEstran, config_modeles: ConfigModeles
) -> AgentAssemble:
    """Boucle de l'agent avec les modules par défaut, instrumentés (ET-OBS-01)."""
    base = dossier.agent_db(agent)
    kanban_reel = KanbanSQLite(base)
    journal_reel = JournalBoucleSQLite(base, dossier.objets)
    memoire_reelle = MemoireSQLite(base, embedder=_embedder(dossier))
    bible_reelle = BibleSQLite(base)
    curation_reelle = JournalCurationSQLite(base)
    memoire = instrumenter(memoire_reelle, Memoire)
    bible = instrumenter(bible_reelle, Bible)
    appel = AppelModeles(config_modeles, FournisseurLiteLLM)
    curation = Curation(
        instrumenter(CurateurModele(appel, agent), Curateur),
        memoire,
        bible,
        instrumenter(curation_reelle, JournalCuration),
        config.memoire,
        agent=agent,
    )
    archive = ArchiveMemoire(memoire)

    async def compter(messages: Sequence[MessageModele], ctx: dict[str, Any]) -> tuple[int, int]:
        niveau = Niveau(ctx.get("niveau") or Niveau.STANDARD.value)
        return await appel.compter_pour_niveau(niveau, messages, agent)

    compaction = Compaction(
        instrumenter(CompacteurModele(appel, archive, agent=agent), Compacteur),
        archive,
        config.compaction,
        compteur=compter,
    )
    boucle = BoucleAgentique(
        agent=agent,
        kanban=instrumenter(kanban_reel, Kanban),
        journal=instrumenter(journal_reel, JournalBoucle),
        generateur=appel,
        validateur=ValidateurModele(appel, agent),
        outils=[OutilRappel(memoire, bible)],
        config=config.boucle,
        curation=curation,
        compaction=compaction,
        contexte_projet=InjecteurContexte(memoire, bible, config.memoire),
    )
    a_fermer = [kanban_reel.fermer, journal_reel.fermer, memoire_reelle.fermer,
                bible_reelle.fermer, curation_reelle.fermer]  # fmt: skip
    return AgentAssemble(boucle, appel, a_fermer)


def _embedder(dossier: DossierDonnees) -> Embedder | None:
    """Embedding local du RAG s'il est téléchargé ; sinon recherche plein texte seule."""
    from estran.modules.rag.embedding import (
        E5_SMALL_INT8,
        EmbedderONNX,
        dossier_modele,
        modele_present,
    )

    chemin = dossier_modele(dossier.racine, E5_SMALL_INT8)
    if not modele_present(E5_SMALL_INT8, chemin):
        return None
    return EmbedderONNX(chemin)


def executer_agent(
    agent: str, dossier: DossierDonnees, config: ConfigEstran, fichiers: FichiersConfig
) -> int:
    """Point d'entrée du processus d'agent ; rend le code de sortie."""
    flux_sortie = sys.stdout.buffer
    entree = sys.stdin.fileno()
    sys.stdout = sys.stderr  # la sortie standard n'appartient qu'au protocole
    sortie = SortieLiaison(flux_sortie)
    ancien_bus = definir_bus(BusEvenements())
    if config.telemetrie.actif:
        bus().brancher(PuitsLiaison(sortie))
    try:
        assemble = assembler(agent, dossier, config, fichiers.charger_modeles())
    except Exception as exc:
        print(f"Agent {agent} : assemblage impossible : {exc}", file=sys.stderr)
        sortie.fermer()
        definir_bus(ancien_bus)
        return 1

    async def recharger() -> None:
        # Validée en entier avant d'être appliquée ; une erreur laisse l'ancienne active.
        assemble.appel.remplacer_config(fichiers.charger_modeles())

    async def principal() -> None:
        travailleur = TravailleurAgent(
            assemble.boucle, sortie.envoyer, config.superviseur, recharger=recharger
        )
        boucle = asyncio.get_running_loop()
        lire_commandes(entree, boucle, travailleur.commande, travailleur.arreter)
        _ignorer_interruptions()
        await travailleur.executer()

    try:
        asyncio.run(principal())
    finally:
        assemble.fermer()
        sortie.fermer()
        definir_bus(ancien_bus)
    return 0


def _ignorer_interruptions() -> None:
    """Ctrl+C vise le superviseur : c'est lui qui demande à l'agent de s'arrêter."""
    with contextlib.suppress(ValueError, OSError):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
