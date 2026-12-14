"""Migration d'une installation vers une autre machine (EF-MIG-01 à 05, ADR 0042).

Parcours, que l'assistant d'installation et la ligne de commande suivent :

1. **récupérer** le dépôt d'état : clone d'un dépôt GitHub privé, d'un dossier (disque
   externe, partage réseau) ou d'une archive d'export ``.zip`` (:func:`recuperer`) ;
2. **analyser** un point (:meth:`MigrationMachine.analyser`) : version du format, machine
   et système d'origine, agents, secrets nommés par la configuration et absents du coffre,
   chemins locaux introuvables ici (dossiers autorisés des projets, chemins de la
   configuration) avec une réassociation proposée, verrous d'instance encore valides ;
3. **importer** (:meth:`MigrationMachine.importer`) : secrets saisis rangés dans le coffre,
   restauration du point avec sa configuration (migrations de schéma appliquées, contrôle
   d'intégrité par réexport : EF-MIG-03, 04), chemins réassociés dans la configuration et
   dans les projets, verrous périmés repris si on l'a confirmé (EF-MIG-05), index à
   reconstruire listés.

Une machine d'origine Windows et une machine cible Raspberry Pi (ou l'inverse) ne diffèrent
que par les chemins : tout le reste du dépôt est en UTF-8 et fins de ligne LF (EF-MIG-02).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import yaml

from estran.interfaces.systeme import Coffre
from estran.persistance.sauvegarde.chiffrement import Chiffreur
from estran.persistance.sauvegarde.depot_git import DepotGit
from estran.persistance.sauvegarde.distant import (
    BilanClone,
    Distant,
    ErreurDistant,
    client_lfs,
    cloner,
    lire_archive_zip,
)
from estran.persistance.sauvegarde.manifeste import NOM_MANIFESTE, VERSION_FORMAT, Manifeste
from estran.persistance.sauvegarde.points import PointsSauvegarde, ResultatPoint
from estran.persistance.sauvegarde.restauration import RapportRestauration, Restauration
from estran.persistance.sauvegarde.verrou import NOM_VERROU, InfoVerrou, VerrouInstance

#: Clés YAML dont la valeur est le *nom* d'un secret du coffre (jamais sa valeur).
_MOTIF_CLE_SECRET = re.compile(r"^secret(?:_\w+)?$")
_MOTIF_CHEMIN_WINDOWS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\]+\\)")
_RACINE_PERSO = (
    re.compile(r"^([A-Za-z]:[\\/](?:Users|Utilisateurs|Documents and Settings)[\\/][^\\/]+)", re.I),
    re.compile(r"^(/Users/[^/]+)"),
    re.compile(r"^(/home/[^/]+)"),
    re.compile(r"^(/root)(?:/|$)"),
)
#: Caractères qui terminent un chemin dans une ligne YAML.
_FIN_CHEMIN = "\n\"'#,]}"


class ErreurMigration(RuntimeError):
    """La migration ne peut pas se faire en l'état ; le message dit quoi faire."""


# --- récupérer le dépôt ----------------------------------------------------------------------


def recuperer(
    source: str,
    destination: Path,
    *,
    jeton: str | None = None,
    chiffreur: Chiffreur | None = None,
    fabrique_lfs: Any = client_lfs,
) -> BilanClone:
    """Amène le dépôt d'état de ``source`` dans ``destination`` (absent ou vide).

    ``source`` : adresse https, dossier contenant un dépôt, ou archive ``.zip`` d'export.
    """
    chemin = Path(source).expanduser()
    if not source.startswith(("https://", "http://")) and chemin.suffix.lower() == ".zip":
        if not chemin.is_file():
            raise ErreurMigration(f"Archive introuvable : {chemin}")
        provisoire = Path(tempfile.mkdtemp(prefix="estran-import-"))
        try:
            depot = lire_archive_zip(chemin, provisoire)
            return cloner(
                Distant(str(depot)), destination, None, chiffreur, fabrique_lfs=fabrique_lfs
            )
        finally:
            shutil.rmtree(provisoire, ignore_errors=True)
    return cloner(Distant(source), destination, jeton, chiffreur, fabrique_lfs=fabrique_lfs)


def exporter_archive(points: PointsSauvegarde, sortie: Path) -> Path:
    """Point complet puis archive ``.zip`` du dépôt d'état, objets LFS compris (EF-INS-08).

    ``sortie`` : fichier (``.zip`` ajouté si absent) ou dossier existant, où le fichier
    ``estran-export-<date>.zip`` est créé. Rend le chemin du fichier écrit.
    """
    points.creer("export", type="auto", declencheur="export", complet=True)
    if sortie.is_dir():
        sortie = sortie / f"estran-export-{datetime.now(UTC):%Y%m%d-%H%M%S}.zip"
    elif sortie.suffix.lower() != ".zip":
        sortie = sortie.with_name(sortie.name + ".zip")
    sortie.parent.mkdir(parents=True, exist_ok=True)
    racine = points.chemin_depot
    provisoire = sortie.with_name(sortie.name + ".tmp")
    with zipfile.ZipFile(provisoire, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for fichier in sorted(racine.rglob("*")):
            relatif = fichier.relative_to(racine)
            if not fichier.is_file() or _exclu_de_l_archive(relatif):
                continue
            archive.write(fichier, (Path("etat-estran") / relatif).as_posix())
    provisoire.replace(sortie)
    return sortie


def _exclu_de_l_archive(relatif: Path) -> bool:
    parties = relatif.parts
    if parties[:1] != (".git",):
        return False
    # États propres à cette machine : correspondances du miroir, envoi, verrous du point.
    return len(parties) == 2 and parties[1] in {
        "estran-distant.json",
        "estran-miroir.json",
        "estran-point.lock",
        "index.lock",
    }


# --- analyse ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class SecretRequis:
    nom: str
    fichiers: tuple[str, ...]
    present: bool


@dataclass(frozen=True)
class CheminAReassocier:
    """Un préfixe de chemins introuvables ici, avec la réassociation proposée."""

    ancien: str
    occurrences: tuple[str, ...]
    proposition: str | None


@dataclass(frozen=True)
class Analyse:
    point: str
    commit: str
    cree_le: str
    format: int
    format_compatible: bool
    version_estran: str
    machine_origine: dict[str, str]
    agents: tuple[str, ...]
    secrets: tuple[SecretRequis, ...]
    chemins: tuple[CheminAReassocier, ...]
    verrous_actifs: tuple[InfoVerrou, ...]
    verrous_perimes: tuple[InfoVerrou, ...]
    points_disponibles: tuple[str, ...]

    @property
    def secrets_manquants(self) -> list[str]:
        return [s.nom for s in self.secrets if not s.present]

    def en_dict(self) -> dict[str, Any]:
        return {
            "point": self.point,
            "commit": self.commit,
            "cree_le": self.cree_le,
            "format": self.format,
            "format_compatible": self.format_compatible,
            "version_estran": self.version_estran,
            "machine_origine": dict(self.machine_origine),
            "agents": list(self.agents),
            "secrets": [
                {"nom": s.nom, "fichiers": list(s.fichiers), "present": s.present}
                for s in self.secrets
            ],
            "chemins": [
                {
                    "ancien": c.ancien,
                    "occurrences": list(c.occurrences),
                    "proposition": c.proposition,
                }
                for c in self.chemins
            ],
            "verrous_actifs": [v.en_dict() for v in self.verrous_actifs],
            "verrous_perimes": [v.en_dict() for v in self.verrous_perimes],
            "points_disponibles": list(self.points_disponibles),
        }


@dataclass(frozen=True)
class RapportMigration:
    analyse: Analyse
    restauration: RapportRestauration
    secrets_enregistres: tuple[str, ...]
    chemins_reassocies: dict[str, str]
    fichiers_config_modifies: tuple[str, ...]
    projets_modifies: int
    verrous_repris: tuple[str, ...]
    index_a_reconstruire: tuple[str, ...]
    point_final: ResultatPoint | None = None
    remarques: list[str] = field(default_factory=list)


def _secrets_dans(donnees: Any, fichier: str, trouves: dict[str, set[str]]) -> None:
    if isinstance(donnees, Mapping):
        for cle, valeur in donnees.items():
            if isinstance(cle, str) and _MOTIF_CLE_SECRET.match(cle) and isinstance(valeur, str):
                if valeur.strip():
                    trouves.setdefault(valeur.strip(), set()).add(fichier)
            else:
                _secrets_dans(valeur, fichier, trouves)
    elif isinstance(donnees, list):
        for element in donnees:
            _secrets_dans(element, fichier, trouves)


def est_chemin_absolu(valeur: str) -> bool:
    """Chemin absolu Windows (``C:\\…``, ``\\\\serveur\\…``) ou POSIX (``/…``) ; pas d'URL."""
    if "://" in valeur or "\n" in valeur or len(valeur) < 2:
        return False
    return bool(_MOTIF_CHEMIN_WINDOWS.match(valeur)) or (
        valeur.startswith("/") and not valeur.startswith("//")
    )


def _chaines(donnees: Any) -> Iterator[str]:
    if isinstance(donnees, str):
        yield donnees
    elif isinstance(donnees, Mapping):
        for valeur in donnees.values():
            yield from _chaines(valeur)
    elif isinstance(donnees, list):
        for element in donnees:
            yield from _chaines(element)


def _existe_ici(chemin: str) -> bool:
    if _MOTIF_CHEMIN_WINDOWS.match(chemin) and os.name != "nt":
        return False
    try:
        return Path(chemin).exists()
    except OSError:
        return False


def racine_et_proposition(chemin: str, accueil: Path | None = None) -> tuple[str, str | None]:
    """Préfixe à réassocier pour ``chemin`` et sa cible proposée sur cette machine.

    Un chemin sous le dossier personnel de l'ancienne machine (``C:\\Users\\x``,
    ``/Users/x``, ``/home/x``) est proposé sous le dossier personnel d'ici ; un autre chemin
    est proposé tel quel par son dossier parent, sans cible (l'utilisateur choisit).
    """
    accueil = accueil or Path.home()
    for motif in _RACINE_PERSO:
        trouve = motif.match(chemin)
        if trouve:
            return trouve[1], str(accueil)
    if _MOTIF_CHEMIN_WINDOWS.match(chemin):
        parent = str(PureWindowsPath(chemin).parent)
    else:
        parent = str(PurePosixPath(chemin).parent)
    return parent, None


def _style_windows(chemin: str) -> bool:
    return bool(_MOTIF_CHEMIN_WINDOWS.match(chemin)) or ("\\" in chemin and "/" not in chemin)


def reassocier(chemin: str, correspondances: Mapping[str, str]) -> str:
    """Remplace le plus long préfixe connu de ``chemin`` et convertit les séparateurs."""
    for ancien in sorted(correspondances, key=len, reverse=True):
        nouveau = correspondances[ancien]
        if not _commence_par(chemin, ancien):
            continue
        reste = chemin[len(ancien) :]
        separateur = "\\" if _style_windows(nouveau) else "/"
        reste = re.sub(r"[\\/]+", separateur.replace("\\", "\\\\"), reste)
        if reste and not reste.startswith(separateur) and not nouveau.endswith(("/", "\\")):
            reste = separateur + reste
        return nouveau.rstrip("/\\") + reste if reste else nouveau
    return chemin


def _commence_par(chemin: str, prefixe: str) -> bool:
    insensible = bool(_MOTIF_CHEMIN_WINDOWS.match(prefixe))
    a, b = (chemin.lower(), prefixe.lower()) if insensible else (chemin, prefixe)
    if not a.startswith(b):
        return False
    return len(a) == len(b) or a[len(b)] in "/\\" or b.endswith(("/", "\\"))


def reassocier_texte_yaml(texte: str, correspondances: Mapping[str, str]) -> str:
    """Applique les réassociations dans un YAML sans perdre ses commentaires ni sa mise en
    forme : chaque occurrence d'un ancien préfixe est remplacée jusqu'à la fin du chemin."""
    if not correspondances:
        return texte
    # Dans une chaîne YAML entre guillemets doubles, « C:\\Users » s'écrit avec des
    # barres doublées : on cherche aussi cette forme.
    correspondances = {
        **correspondances,
        **{a.replace("\\", "\\\\"): n for a, n in correspondances.items() if "\\" in a},
    }
    motifs = "|".join(re.escape(a) for a in sorted(correspondances, key=len, reverse=True))
    expression = re.compile(rf"(?:{motifs})(?:[\\/][^{re.escape(_FIN_CHEMIN)}]*)?", re.I)

    def remplacer(trouve: re.Match[str]) -> str:
        complet = trouve[0]
        coupe = complet.rstrip()
        return reassocier(coupe, correspondances) + complet[len(coupe) :]

    return expression.sub(remplacer, texte)


class MigrationMachine:
    """Analyse et import d'un dépôt d'état venu d'une autre machine."""

    def __init__(self, points: PointsSauvegarde, coffre: Coffre) -> None:
        self.points = points
        self.coffre = coffre

    # --- analyse -----------------------------------------------------------------------------

    def _point(self, depot: DepotGit, reference: str | None) -> tuple[str, str]:
        etiquettes = depot.etiquettes()
        if reference is None:
            if not etiquettes:
                raise ErreurMigration("Le dépôt ne contient aucun point de sauvegarde.")
            derniere = max(etiquettes, key=lambda e: e.nom)
            return derniere.nom, derniere.commit
        try:
            return reference, depot.resoudre(reference)
        except Exception as exc:
            raise ErreurMigration(f"Point introuvable : {reference}") from exc

    def analyser(self, reference: str | None = None, *, accueil: Path | None = None) -> Analyse:
        depot = DepotGit.ouvrir(self.points.chemin_depot)
        try:
            nom_point, commit = self._point(depot, reference)
            brut_manifeste = depot.lire_fichier(commit, NOM_MANIFESTE)
            if brut_manifeste is None:
                raise ErreurMigration("Ce point n'a pas de manifeste : dépôt d'état invalide.")
            manifeste = Manifeste.depuis_yaml(brut_manifeste.decode("utf-8"))
            secrets: dict[str, set[str]] = {}
            chemins: dict[str, tuple[list[str], str | None]] = {}
            verrous: list[InfoVerrou] = []
            for chemin, contenu in depot.lire_arbre(commit):
                if chemin.startswith("config/") and chemin.endswith((".yaml", ".yml")):
                    try:
                        donnees = yaml.safe_load(contenu.decode("utf-8"))
                    except yaml.YAMLError:
                        continue
                    _secrets_dans(donnees, chemin, secrets)
                    for valeur in _chaines(donnees):
                        self._noter_chemin(valeur, chemin, chemins, accueil)
                elif chemin.endswith("/kanban/projets.jsonl"):
                    for ligne in contenu.decode("utf-8").splitlines():
                        with contextlib.suppress(ValueError, TypeError, AttributeError):
                            projet = json.loads(ligne)
                            for dossier in projet.get("dossiers_autorises") or []:
                                if isinstance(dossier, str):
                                    origine = f"{chemin} : projet « {projet.get('nom')} »"
                                    self._noter_chemin(dossier, origine, chemins, accueil)
                elif chemin.endswith("/" + NOM_VERROU) and chemin.startswith("agents/"):
                    agent = chemin.split("/")[1]
                    info = _lire_verrou(contenu, agent)
                    if info is not None and info.machine_id != self.points.machine.id:
                        verrous.append(info)
            disponibles = tuple(sorted((e.nom for e in depot.etiquettes()), reverse=True))
        finally:
            depot.fermer()
        maintenant = datetime.now(UTC)
        agents = tuple(
            sorted(p.split("/", 1)[1] for p in manifeste.bases if p.startswith("agents/"))
        )
        return Analyse(
            point=nom_point,
            commit=commit,
            cree_le=manifeste.cree_le,
            format=manifeste.format,
            format_compatible=manifeste.format <= VERSION_FORMAT,
            version_estran=manifeste.estran,
            machine_origine=dict(manifeste.machine),
            agents=agents,
            secrets=tuple(
                SecretRequis(nom, tuple(sorted(f)), self.coffre.lire(nom) is not None)
                for nom, f in sorted(secrets.items())
            ),
            chemins=tuple(
                CheminAReassocier(ancien, tuple(occ), prop)
                for ancien, (occ, prop) in sorted(chemins.items())
            ),
            verrous_actifs=tuple(v for v in verrous if not v.perime(maintenant)),
            verrous_perimes=tuple(v for v in verrous if v.perime(maintenant)),
            points_disponibles=disponibles,
        )

    @staticmethod
    def _noter_chemin(
        valeur: str,
        origine: str,
        chemins: dict[str, tuple[list[str], str | None]],
        accueil: Path | None,
    ) -> None:
        if not est_chemin_absolu(valeur) or _existe_ici(valeur):
            return
        ancien, proposition = racine_et_proposition(valeur, accueil)
        occurrences, _ = chemins.setdefault(ancien, ([], proposition))
        if origine not in occurrences:
            occurrences.append(origine)

    # --- import ------------------------------------------------------------------------------

    def importer(
        self,
        reference: str | None = None,
        *,
        reassociations: Mapping[str, str] | None = None,
        secrets: Mapping[str, str] | None = None,
        reprendre_verrous_perimes: bool = False,
        accueil: Path | None = None,
    ) -> RapportMigration:
        analyse = self.analyser(reference, accueil=accueil)
        if not analyse.format_compatible:
            raise ErreurMigration(
                f"Ce dépôt a été écrit par une version plus récente d'Estran "
                f"({analyse.version_estran}, format {analyse.format}) : mettez Estran à jour ici "
                "avant d'importer."
            )
        if analyse.verrous_actifs:
            noms = ", ".join(f"{v.agent} sur {v.machine_nom}" for v in analyse.verrous_actifs)
            raise ErreurMigration(
                f"Agent(s) encore actif(s) ailleurs : {noms}. Arrêtez Estran sur l'ancienne "
                "machine et attendez la fin du bail (10 minutes au plus) avant d'importer."
            )
        if analyse.verrous_perimes and not reprendre_verrous_perimes:
            noms = ", ".join(f"{v.agent} ({v.machine_nom})" for v in analyse.verrous_perimes)
            raise ErreurMigration(
                f"Verrou(s) d'instance expiré(s) : {noms}. Confirmez que l'ancienne machine "
                "n'exécute plus ces agents pour les reprendre ici."
            )

        enregistres = []
        for nom, valeur in (secrets or {}).items():
            if valeur:
                self.coffre.ecrire(nom, valeur)
                enregistres.append(nom)

        correspondances = {a: n for a, n in (reassociations or {}).items() if a and n}
        restauration = Restauration(self.points).restaurer(
            analyse.commit, agents_arretes=True, avec_config=True
        )

        modifies = self._reassocier_config(correspondances)
        projets = self._reassocier_projets(correspondances)
        repris = []
        for info in analyse.verrous_perimes:
            VerrouInstance(self.points.chemin_depot, info.agent, self.points.machine).acquerir(
                reprendre_perime=True
            )
            repris.append(info.agent)

        remarques = [
            f"Secret toujours manquant : {nom}"
            for nom in analyse.secrets_manquants
            if nom not in enregistres
        ]
        point_final = None
        if modifies or projets or repris:
            point_final = self.points.creer(
                "apres-migration", type="auto", declencheur="migration", complet=True
            )
        return RapportMigration(
            analyse=analyse,
            restauration=restauration,
            secrets_enregistres=tuple(sorted(enregistres)),
            chemins_reassocies=dict(correspondances),
            fichiers_config_modifies=tuple(modifies),
            projets_modifies=projets,
            verrous_repris=tuple(repris),
            index_a_reconstruire=tuple(
                f"{agent} : {nom}" for agent in analyse.agents for nom in ("mémoire", "RAG")
            ),
            point_final=point_final,
            remarques=remarques,
        )

    def _reassocier_config(self, correspondances: Mapping[str, str]) -> list[str]:
        dossier = self.points.dossier_config
        if not correspondances or dossier is None or not dossier.is_dir():
            return []
        modifies = []
        for fichier in sorted([*dossier.rglob("*.yaml"), *dossier.rglob("*.yml")]):
            if not fichier.is_file():
                continue
            rel = fichier.relative_to(dossier)
            if any(part.startswith(".") for part in rel.parts):
                continue
            texte = fichier.read_text(encoding="utf-8")
            nouveau = reassocier_texte_yaml(texte, correspondances)
            if nouveau != texte:
                fichier.write_text(nouveau, encoding="utf-8", newline="\n")
                modifies.append(rel.as_posix())
        return modifies

    def _reassocier_projets(self, correspondances: Mapping[str, str]) -> int:
        if not correspondances:
            return 0
        total = 0
        for agent in self.points.dossier.agents_existants():
            with closing(sqlite3.connect(self.points.dossier.agent_db(agent))) as connexion:
                lignes = connexion.execute("SELECT id, dossiers_autorises FROM projet").fetchall()
                for identifiant, brut in lignes:
                    dossiers = json.loads(brut or "[]")
                    nouveaux = [
                        reassocier(d, correspondances) if isinstance(d, str) else d
                        for d in dossiers
                    ]
                    if nouveaux != dossiers:
                        connexion.execute(
                            "UPDATE projet SET dossiers_autorises = ? WHERE id = ?",
                            (json.dumps(nouveaux, ensure_ascii=False), identifiant),
                        )
                        total += 1
                connexion.commit()
        return total


def _lire_verrou(contenu: bytes, agent: str) -> InfoVerrou | None:
    from estran.persistance.schema.socle import FORMAT_HORODATAGE

    try:
        donnees = json.loads(contenu.decode("utf-8"))
        return InfoVerrou(
            agent=agent,
            machine_id=str(donnees["machine"]["id"]),
            machine_nom=str(donnees["machine"]["nom"]),
            depuis=datetime.strptime(donnees["depuis"], FORMAT_HORODATAGE).replace(tzinfo=UTC),
            echeance=datetime.strptime(donnees["echeance"], FORMAT_HORODATAGE).replace(tzinfo=UTC),
        )
    except (KeyError, TypeError, ValueError):
        return None


__all__ = [
    "Analyse",
    "CheminAReassocier",
    "ErreurDistant",
    "ErreurMigration",
    "MigrationMachine",
    "RapportMigration",
    "SecretRequis",
    "est_chemin_absolu",
    "exporter_archive",
    "racine_et_proposition",
    "reassocier",
    "reassocier_texte_yaml",
    "recuperer",
]
