"""Restaurer un point de sauvegarde (ET-SAV-03, ET-SAV-04, EF-SAV-05 à 07, EF-MIG-03, 04).

Déroulé :

1. refuser si un agent de cette machine tourne encore (verrou d'instance valide), sauf si
   l'appelant (le superviseur) affirme les avoir arrêtés ;
2. prendre un point de sauvegarde automatique de l'état courant ;
3. lire le commit du point : manifeste, fichiers de données, pointeurs LFS ;
4. pour chaque base : créer une base neuve au schéma du point (révision du manifeste),
   y importer les lignes, contrôler les clés étrangères ;
5. contrôle d'intégrité (EF-MIG-04) : réexporter la base neuve et comparer chaque fichier
   (nombre de lignes et empreinte SHA-256) au manifeste ;
6. appliquer les migrations jusqu'au schéma courant (export plus ancien, EF-MIG-03) ;
7. remettre dans le magasin d'objets les objets absents ;
8. bascule : les bases actuelles partent dans ``sauvegardes/avant-restauration-<date>/``,
   les neuves prennent leur place ;
9. point de sauvegarde complet « après restauration », pour que l'arbre du dépôt d'état
   reflète de nouveau les bases.

La liste des points de sauvegarde (table ``point_sauvegarde``) n'est pas restaurée : elle
décrit l'historique du dépôt, qui ne recule pas. Le redémarrage des agents et la
réindexation RAG en tâche de fond reviennent au superviseur (étape 1.6, lot 3).

``apercu`` donne, avant de restaurer, ce que le propriétaire doit savoir : les actions
externes faites depuis le point, qui ne seront pas annulées (EF-SAV-07), et les actions
« en cours » ou « inconnue » du point, à vérifier avant reprise (ET-SAV-04).
"""

from __future__ import annotations

import contextlib
import json
import shutil
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from alembic.util import CommandError

from estran.persistance.migration import Base, migrer
from estran.persistance.moteur import verifier_integrite
from estran.persistance.sauvegarde import brut
from estran.persistance.sauvegarde.arborescence import PREFIXE_AGENTS, PREFIXE_COMMUN
from estran.persistance.sauvegarde.depot_git import DepotGit, ErreurDepot
from estran.persistance.sauvegarde.export_depot import SourceBase, planifier
from estran.persistance.sauvegarde.manifeste import NOM_MANIFESTE, VERSION_FORMAT, Manifeste
from estran.persistance.sauvegarde.points import Pause, PointsSauvegarde, ResultatPoint
from estran.persistance.sauvegarde.verrou import VerrouInstance

STATUTS_A_VERIFIER = ("en_cours", "inconnue")
STATUT_FAITE = "faite"
SUFFIXES_SQLITE = ("", "-wal", "-shm")


class ErreurRestauration(RuntimeError):
    """La restauration est impossible ; l'installation n'a pas été modifiée."""


class AgentsActifs(ErreurRestauration):
    """Des agents tournent encore sur cette machine."""


@dataclass(frozen=True)
class ActionExterne:
    agent: str
    id: str
    outil: str
    statut: str
    boucle_id: str


@dataclass(frozen=True)
class Apercu:
    commit: str
    cree_le: str
    machine: str
    agents: tuple[str, ...]
    #: Actions faites depuis le point : leur effet ne sera pas annulé (EF-SAV-07).
    actions_faites_depuis: tuple[ActionExterne, ...]
    #: Actions « en cours » ou « inconnue » dans le point (ET-SAV-04).
    actions_a_verifier: tuple[ActionExterne, ...]


@dataclass(frozen=True)
class RapportRestauration:
    commit: str
    agents: tuple[str, ...]
    commun_restauree: bool
    point_avant: ResultatPoint | None
    point_apres: ResultatPoint | None
    actions_a_verifier: tuple[ActionExterne, ...]
    objets_restaures: int
    anciennes_donnees: Path
    config_restauree: bool
    controles: tuple[str, ...] = field(default=())


def _prefixe_vers_agent(prefixe: str) -> str | None:
    if prefixe.startswith(PREFIXE_AGENTS + "/"):
        return prefixe.split("/", 1)[1]
    return None


class Restauration:
    def __init__(self, points: PointsSauvegarde) -> None:
        self.points = points
        self.dossier = points.dossier

    # --- lecture du point ----------------------------------------------------------------------

    def _lire_point(self, depot: DepotGit, reference: str) -> tuple[str, Manifeste]:
        commit = depot.resoudre(reference)
        brut_manifeste = depot.lire_fichier(commit, NOM_MANIFESTE)
        if brut_manifeste is None:
            raise ErreurRestauration(f"Le commit {commit[:12]} n'est pas un point de sauvegarde.")
        manifeste = Manifeste.depuis_yaml(brut_manifeste.decode("utf-8"))
        if manifeste.format > VERSION_FORMAT:
            raise ErreurRestauration(
                f"Ce point vient d'une version plus récente d'Estran (format {manifeste.format},"
                f" cette version lit jusqu'au format {VERSION_FORMAT}) : mettez Estran à jour."
            )
        return commit, manifeste

    def _selection(self, manifeste: Manifeste, agents: Iterable[str] | None) -> list[str]:
        """Préfixes des bases à restaurer : tout, ou seulement certains agents (EF-SAV-06)."""
        disponibles = sorted(manifeste.bases)
        if agents is None:
            return disponibles
        voulus = {f"{PREFIXE_AGENTS}/{a}" for a in agents}
        absents = voulus - set(disponibles)
        if absents:
            noms = ", ".join(sorted(a.split("/", 1)[1] for a in absents))
            raise ErreurRestauration(f"Agent(s) absent(s) de ce point : {noms}")
        return sorted(voulus)

    @staticmethod
    def _actions_du_point(
        depot: DepotGit, commit: str, manifeste: Manifeste, prefixes: list[str]
    ) -> list[ActionExterne]:
        actions = []
        for chemin, entree in sorted(manifeste.fichiers.items()):
            if entree.table != "action":
                continue
            prefixe = "/".join(chemin.split("/")[:2])
            agent = _prefixe_vers_agent(prefixe)
            if prefixe not in prefixes or agent is None:
                continue
            contenu = depot.lire_fichier(commit, chemin) or b""
            for ligne in contenu.decode("utf-8").splitlines():
                if ligne.strip():
                    d = json.loads(ligne)
                    actions.append(
                        ActionExterne(agent, d["id"], d["outil"], d["statut"], d["boucle_id"])
                    )
        return actions

    def _actions_actuelles(self, agent: str) -> list[ActionExterne]:
        chemin = self.dossier.agent_db(agent)
        if not chemin.is_file():
            return []
        with brut.connexion_lecture(chemin) as connexion:
            if "action" not in brut.tables(connexion):
                return []
            return [
                ActionExterne(agent, r[0], r[1], r[2], r[3])
                for r in connexion.execute(
                    "SELECT id, outil, statut, boucle_id FROM action ORDER BY id"
                )
            ]

    def apercu(self, reference: str, agents: Iterable[str] | None = None) -> Apercu:
        depot = DepotGit.ouvrir(self.points.chemin_depot)
        try:
            commit, manifeste = self._lire_point(depot, reference)
            prefixes = self._selection(manifeste, agents)
            du_point = self._actions_du_point(depot, commit, manifeste, prefixes)
        finally:
            depot.fermer()
        noms = tuple(a for p in prefixes if (a := _prefixe_vers_agent(p)) is not None)
        faites_au_point = {(a.agent, a.id) for a in du_point if a.statut == STATUT_FAITE}
        faites_depuis = [
            action
            for agent in noms
            for action in self._actions_actuelles(agent)
            if action.statut == STATUT_FAITE and (agent, action.id) not in faites_au_point
        ]
        return Apercu(
            commit=commit,
            cree_le=manifeste.cree_le,
            machine=manifeste.machine.get("nom", "?"),
            agents=noms,
            actions_faites_depuis=tuple(faites_depuis),
            actions_a_verifier=tuple(a for a in du_point if a.statut in STATUTS_A_VERIFIER),
        )

    # --- restauration --------------------------------------------------------------------------

    def _verifier_agents_arretes(self, agents: Iterable[str]) -> None:
        actifs = []
        for agent in sorted(set(agents)):
            verrou = VerrouInstance(self.points.chemin_depot, agent, self.points.machine)
            info = verrou.lire()
            if info is not None and verrou.a_moi(info) and not info.perime():
                actifs.append(agent)
        if actifs:
            raise AgentsActifs(
                f"Agent(s) en cours d'exécution sur cette machine : {', '.join(actifs)}. "
                "Arrêtez-les avant de restaurer."
            )

    def restaurer(
        self,
        reference: str,
        *,
        agents: Iterable[str] | None = None,
        agents_arretes: bool = False,
        avec_config: bool = False,
        pause: Pause | None = None,
    ) -> RapportRestauration:
        partielle = agents is not None
        depot = DepotGit.ouvrir(self.points.chemin_depot)
        try:
            commit, manifeste = self._lire_point(depot, reference)
            prefixes = self._selection(manifeste, agents)
        finally:
            depot.fermer()
        noms = [a for p in prefixes if (a := _prefixe_vers_agent(p)) is not None]
        if not agents_arretes:
            self._verifier_agents_arretes([*noms, *self.dossier.agents_existants()])

        point_avant = None
        if self.dossier.commun_db.is_file():
            point_avant = self.points.creer(
                f"avant-restauration-{commit[:12]}",
                type="auto",
                declencheur="avant_restauration",
                pause=pause,
            )

        horodatage = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        travail = self.dossier.racine / "sauvegardes" / f"restauration-{horodatage}"
        anciennes = self.dossier.racine / "sauvegardes" / f"avant-restauration-{horodatage}"
        depot = DepotGit.ouvrir(self.points.chemin_depot)
        try:
            neuves, controles = self._construire(depot, commit, manifeste, prefixes, travail)
            objets = self._restaurer_objets(depot, commit)
            config = self._restaurer_config(depot, commit, anciennes) if avec_config else False
        except BaseException:
            shutil.rmtree(travail, ignore_errors=True)
            raise
        finally:
            depot.fermer()

        if PREFIXE_COMMUN in neuves:
            self._conserver_points(neuves[PREFIXE_COMMUN])
        self._basculer(neuves, anciennes, remplacer_tous_les_agents=not partielle)
        shutil.rmtree(travail, ignore_errors=True)

        actions = tuple(
            a
            for agent in noms
            for a in self._actions_actuelles(agent)
            if a.statut in STATUTS_A_VERIFIER
        )
        point_apres = self.points.creer(
            f"apres-restauration-{commit[:12]}",
            type="auto",
            declencheur="restauration",
            complet=True,
        )
        return RapportRestauration(
            commit=commit,
            agents=tuple(noms),
            commun_restauree=PREFIXE_COMMUN in neuves,
            point_avant=point_avant,
            point_apres=point_apres,
            actions_a_verifier=actions,
            objets_restaures=objets,
            anciennes_donnees=anciennes,
            config_restauree=config,
            controles=tuple(controles),
        )

    def _construire(
        self,
        depot: DepotGit,
        commit: str,
        manifeste: Manifeste,
        prefixes: list[str],
        travail: Path,
    ) -> tuple[dict[str, Path], list[str]]:
        neuves: dict[str, Path] = {}
        controles: list[str] = []
        for prefixe in prefixes:
            entree = manifeste.bases[prefixe]
            base = Base.COMMUN if prefixe == PREFIXE_COMMUN else Base.AGENT
            chemin = travail / prefixe / f"{base.value}.db"
            if entree.revision is None:
                raise ErreurRestauration(f"Révision de schéma inconnue pour {prefixe}.")
            try:
                migrer(chemin, base, cible=entree.revision)
            except CommandError as exc:
                raise ErreurRestauration(
                    f"Schéma {entree.revision} de {prefixe} inconnu de cette version d'Estran : "
                    "mettez Estran à jour."
                ) from exc
            nombre = self._importer(depot, commit, manifeste, prefixe, chemin)

            # Contrôle d'intégrité : la base neuve doit se réexporter à l'identique.
            plan = planifier([SourceBase(prefixe, chemin, entree.type)], None, None)
            attendus = manifeste.fichiers_de(prefixe)
            ecarts = sorted(
                c
                for c in set(attendus) | set(plan.fichiers)
                if attendus.get(c) != plan.fichiers.get(c)
            )
            if ecarts:
                raise ErreurRestauration(
                    f"Contrôle d'intégrité échoué pour {prefixe} : {', '.join(ecarts[:10])}"
                )
            migrer(chemin, base)
            if not verifier_integrite(chemin):
                raise ErreurRestauration(f"Base restaurée corrompue : {prefixe}")
            controles.append(
                f"{prefixe} : {nombre} lignes, {len(attendus)} fichiers identiques au point"
            )
            neuves[prefixe] = chemin
        return neuves, controles

    @staticmethod
    def _importer(
        depot: DepotGit, commit: str, manifeste: Manifeste, prefixe: str, chemin: Path
    ) -> int:
        total = 0
        with closing(sqlite3.connect(chemin)) as connexion:
            connexion.execute("PRAGMA foreign_keys=OFF")
            for fichier, entree in sorted(manifeste.fichiers_de(prefixe).items()):
                contenu = depot.lire_fichier(commit, fichier)
                if contenu is None:
                    raise ErreurRestauration(f"Fichier absent du point : {fichier}")
                texte = contenu.decode("utf-8")
                if fichier.endswith(".json"):
                    lignes = [json.loads(texte)]
                else:
                    lignes = [json.loads(x) for x in texte.splitlines() if x.strip()]
                total += brut.inserer_lignes(connexion, entree.table, lignes)
            connexion.commit()
            orphelines = connexion.execute("PRAGMA foreign_key_check").fetchall()
            if orphelines:
                raise ErreurRestauration(
                    f"Clés étrangères orphelines dans {prefixe} : {orphelines[:5]}"
                )
        return total

    def _restaurer_objets(self, depot: DepotGit, commit: str) -> int:
        manquants, restaures = [], 0
        for chemin, contenu in depot.lire_arbre(commit):
            if not chemin.startswith(("assets/", "archive/")):
                continue
            empreinte = chemin.split("/")[-2] + chemin.split("/")[-1]
            if self.points.magasin.existe(empreinte):
                continue
            if not depot.objet_lfs_present(empreinte):
                manquants.append(empreinte)
                continue
            with depot.ouvrir_lfs(empreinte) as flux:
                obtenue = self.points.magasin.deposer_flux(flux)
            if obtenue != empreinte:
                raise ErreurRestauration(f"Objet LFS corrompu : {empreinte}")
            restaures += 1
            del contenu
        if manquants:
            raise ErreurRestauration(
                f"{len(manquants)} objet(s) absent(s) du dépôt d'état (Git LFS) : "
                f"{', '.join(m[:12] for m in manquants[:5])}…"
            )
        return restaures

    def _restaurer_config(self, depot: DepotGit, commit: str, anciennes: Path) -> bool:
        cible = self.points.dossier_config
        if cible is None:
            return False
        for chemin, contenu in depot.lire_arbre(commit):
            if not chemin.startswith("config/"):
                continue
            relatif = chemin.removeprefix("config/")
            destination = cible / relatif
            if destination.is_file():
                copie = anciennes / "config" / relatif
                copie.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destination, copie)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(contenu)
        return True

    def _conserver_points(self, neuve: Path) -> None:
        """Recopie la liste des points dans la base commune neuve."""
        if not self.dossier.commun_db.is_file():
            return
        with brut.connexion_lecture(self.dossier.commun_db) as source:
            lignes = brut.lire_lignes(source, "point_sauvegarde")
        with closing(sqlite3.connect(neuve)) as connexion:
            colonnes = brut.colonnes(connexion, "point_sauvegarde")
            brut.inserer_lignes(
                connexion,
                "point_sauvegarde",
                ({k: v for k, v in ligne.items() if k in colonnes} for ligne in lignes),
            )
            connexion.commit()

    def _basculer(
        self, neuves: dict[str, Path], anciennes: Path, *, remplacer_tous_les_agents: bool
    ) -> None:
        """Met les bases actuelles de côté et installe les neuves, avec retour arrière."""
        deplacements: list[tuple[Path, Path]] = []

        def deplacer(source: Path, cible: Path) -> None:
            cible.parent.mkdir(parents=True, exist_ok=True)
            source.replace(cible)
            deplacements.append((source, cible))

        def mettre_de_cote(actuelle: Path, relatif: str) -> None:
            for suffixe in SUFFIXES_SQLITE:
                fichier = actuelle.with_name(actuelle.name + suffixe)
                if fichier.exists():
                    deplacer(fichier, anciennes / (relatif + suffixe))

        try:
            if PREFIXE_COMMUN in neuves:
                mettre_de_cote(self.dossier.commun_db, "commun.db")
            agents_neufs = {
                a: chemin for p, chemin in neuves.items() if (a := _prefixe_vers_agent(p))
            }
            a_retirer = set(agents_neufs)
            if remplacer_tous_les_agents:
                a_retirer |= set(self.dossier.agents_existants())
            for agent in sorted(a_retirer):
                mettre_de_cote(self.dossier.agent_db(agent), f"agents/{agent}/agent.db")
            if PREFIXE_COMMUN in neuves:
                deplacer(neuves[PREFIXE_COMMUN], self.dossier.commun_db)
            for agent, chemin in sorted(agents_neufs.items()):
                deplacer(chemin, self.dossier.agent_db(agent))
        except BaseException:
            for source, cible in reversed(deplacements):
                with contextlib.suppress(OSError):
                    cible.replace(source)
            raise


__all__ = [
    "ActionExterne",
    "AgentsActifs",
    "Apercu",
    "ErreurDepot",
    "ErreurRestauration",
    "RapportRestauration",
    "Restauration",
]
