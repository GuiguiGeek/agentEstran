"""Points de sauvegarde : un commit étiqueté du dépôt d'état (ET-SAV-01, EF-SAV-01 à 04).

Créer un point :

1. mettre les agents en pause à la fin de leur tour (``pause``, fourni par le superviseur) ;
2. copier chaque base à chaud dans un instantané (API de sauvegarde SQLite) ;
3. relancer les agents : la pause ne dure que le temps des copies, pas celui de l'export ;
4. calculer l'export depuis les instantanés (incrémental, ET-SAV-02), en mémoire ;
5. passer le scanner de secrets sur tout ce qui va être écrit (ET-VER-04) ;
6. écrire les fichiers, les pointeurs et les objets LFS, le manifeste ;
7. committer, étiqueter ``sauvegarde/<date>-<nom>``, inscrire le point dans ``commun.db``.

L'export est incrémental quand le dernier point inscrit correspond à la tête du dépôt ;
sinon (premier point, dépôt modifié à la main, commit sans inscription après un crash), il
est complet. Dans tous les cas le résultat est identique : seuls le temps et les écritures
diffèrent.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from estran import __version__
from estran.persistance.dossiers import DossierDonnees
from estran.persistance.identifiants import nouvel_ulid
from estran.persistance.migration import CrochetAvant
from estran.persistance.moteur import sauvegarder_a_chaud
from estran.persistance.objets import MagasinObjets
from estran.persistance.sauvegarde import brut
from estran.persistance.sauvegarde.arborescence import (
    PREFIXE_COMMUN,
    chemin_objet,
    prefixe_agent,
)
from estran.persistance.sauvegarde.depot_git import (
    PREFIXE_ETIQUETTE,
    Changement,
    DepotGit,
    ErreurDepot,
    ecrire_fichier,
    fichiers_sous,
    supprimer_fichier,
)
from estran.persistance.sauvegarde.export_depot import (
    PlanExport,
    SourceBase,
    planifier,
)
from estran.persistance.sauvegarde.manifeste import NOM_MANIFESTE, Manifeste
from estran.persistance.sauvegarde.secrets import (
    FICHIER_AUTORISATIONS,
    Detection,
    ScannerSecrets,
)
from estran.persistance.sauvegarde.verrou import NOM_VERROU, IdentiteMachine
from estran.persistance.schema.socle import FORMAT_HORODATAGE, VERSION_SCHEMA_COMMUN

#: Pause des agents pendant la copie des bases : un gestionnaire de contexte. Le superviseur
#: (étape 1.6) fournit le sien, qui attend la fin du tour courant de chaque agent.
Pause = Callable[[], AbstractContextManager[None]]

#: Objets LFS de cette taille au plus et décodables en UTF-8 : passés au scanner de secrets.
TAILLE_MAX_SCAN = 5 * 1024 * 1024

#: Dernier échec de création d'un point, relatif au dossier de données : lu par la page
#: « Sauvegardes » (ADR 0058). Effacé au premier point réussi.
FICHIER_ECHEC = "sauvegardes/dernier_echec.json"
_EMPREINTE = re.compile(r"[0-9a-f]{64}")

#: Fichiers de configuration copiés dans ``config/`` (jamais ``.env`` ni le coffre).
MOTIF_CONFIG = ("*.yaml", "*.yml")


class SecretsDetectes(RuntimeError):
    """L'export contient des secrets probables : rien n'a été écrit ni committé."""

    def __init__(self, detections: list[Detection]) -> None:
        lignes = "\n".join(f"  - {d}" for d in detections[:20])
        reste = f"\n  … et {len(detections) - 20} autres" if len(detections) > 20 else ""
        super().__init__(
            f"Export bloqué : {len(detections)} secret(s) probable(s).\n{lignes}{reste}\n"
            "Retirez le secret des données, ou, s'il s'agit d'un faux positif, autorisez son "
            "empreinte depuis la page « Sauvegardes » (fichier .secrets-autorises du dépôt "
            "d'état)."
        )
        self.detections = detections


class PointEnCours(RuntimeError):
    """Un autre point de sauvegarde est en cours de création."""


class DonneesAbsentes(RuntimeError):
    """Le dossier de données n'est pas initialisé."""


@dataclass(frozen=True)
class ResultatPoint:
    id: str
    nom: str
    etiquette: str
    commit: str
    exporte_jusqu_a: datetime
    complet: bool
    fichiers_ecrits: int
    fichiers_supprimes: int
    objets_ajoutes: int
    objets_manquants: tuple[str, ...]
    duree_pause_ms: float
    duree_totale_ms: float
    resume: str


@dataclass(frozen=True)
class InfoPoint:
    """Un point inscrit dans ``commun.db`` (liste de l'interface, EF-SAV-04)."""

    id: str
    nom: str
    type: str
    declencheur: str
    cree_le: datetime
    etiquette: str | None
    commit: str | None
    resume: str
    agent: str | None
    carte: str | None
    exporte_jusqu_a: datetime | None = None


def _date(texte: str) -> datetime:
    return datetime.strptime(texte, FORMAT_HORODATAGE).replace(tzinfo=UTC)


@dataclass
class _Ecritures:
    texte: dict[str, str] = field(default_factory=dict)
    suppressions: set[str] = field(default_factory=set)
    objets_nouveaux: dict[str, tuple[str, int]] = field(default_factory=dict)
    objets_manquants: list[str] = field(default_factory=list)


def nom_etiquette(date: datetime, nom: str) -> str:
    """``sauvegarde/<AAAAMMJJTHHMMSSZ>-<nom>``, nom réduit à ce que Git accepte partout."""
    sans_accents = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    propre = re.sub(r"[^a-z0-9]+", "-", sans_accents.lower()).strip("-")[:60] or "point"
    return f"{PREFIXE_ETIQUETTE}{date.astimezone(UTC):%Y%m%dT%H%M%SZ}-{propre}"


@contextlib.contextmanager
def _exclusion(depot: DepotGit) -> Iterator[None]:
    """Un seul point à la fois ; un verrou laissé par un crash expire après 30 minutes."""
    chemin = depot.dossier_git / "estran-point.lock"
    with contextlib.suppress(FileNotFoundError):
        if time.time() - chemin.stat().st_mtime > 1800:
            chemin.unlink()
    try:
        descripteur = os.open(chemin, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise PointEnCours("Un point de sauvegarde est déjà en cours de création.") from None
    os.close(descripteur)
    try:
        yield
    finally:
        chemin.unlink(missing_ok=True)


class PointsSauvegarde:
    """Création, liste et comparaison des points de sauvegarde d'une installation."""

    def __init__(
        self,
        dossier: DossierDonnees,
        depot: Path,
        *,
        dossier_config: Path | None = None,
        machine: IdentiteMachine | None = None,
    ) -> None:
        self.dossier = dossier
        self.chemin_depot = depot
        self.dossier_config = dossier_config
        self.machine = machine or IdentiteMachine.charger(dossier.racine)
        self.magasin = MagasinObjets(dossier.objets)

    # --- création ------------------------------------------------------------------------------

    def creer(
        self,
        nom: str = "manuel",
        *,
        type: str = "manuel",
        declencheur: str = "manuel",
        pause: Pause | None = None,
        complet: bool = False,
        agent: str | None = None,
        carte: str | None = None,
    ) -> ResultatPoint:
        if not self.dossier.commun_db.is_file():
            raise DonneesAbsentes(
                f"Aucune donnée dans {self.dossier.racine} : lancez « estran donnees initialiser »."
            )
        debut = time.perf_counter()
        try:
            depot = DepotGit.ouvrir_ou_creer(self.chemin_depot)
            try:
                with _exclusion(depot):
                    resultat = self._creer(
                        depot, nom, type, declencheur, pause, complet, agent, carte, debut
                    )
            finally:
                depot.fermer()
        except PointEnCours:
            raise  # l'autre point en cours dira lui-même s'il échoue
        except Exception as exc:
            self._noter_echec(exc, nom, type, declencheur, agent, carte)
            raise
        self._fichier_echec.unlink(missing_ok=True)
        return resultat

    # --- échecs et faux positifs (ADR 0058) ----------------------------------------------------

    @property
    def _fichier_echec(self) -> Path:
        return self.dossier.racine / FICHIER_ECHEC

    def _noter_echec(
        self, exc: Exception, nom: str, type_point: str, declencheur: str,
        agent: str | None, carte: str | None,
    ) -> None:  # fmt: skip
        """Garde la trace d'un point non créé, pour que l'interface la montre."""
        detections = exc.detections if isinstance(exc, SecretsDetectes) else []
        echec = {
            "date": datetime.now(UTC).strftime(FORMAT_HORODATAGE),
            "nom": nom,
            "type": type_point,
            "declencheur": declencheur,
            "agent": agent,
            "carte": carte,
            "erreur": str(exc).split("\n", 1)[0] or type(exc).__name__,
            "detections": [
                {"chemin": d.chemin, "ligne": d.ligne, "regle": d.regle, "empreinte": d.empreinte}
                for d in detections[:200]
            ],
            "detections_total": len(detections),
        }
        with contextlib.suppress(OSError):
            self._fichier_echec.parent.mkdir(parents=True, exist_ok=True)
            temporaire = self._fichier_echec.with_suffix(".tmp")
            temporaire.write_text(json.dumps(echec, ensure_ascii=False, indent=1), "utf-8")
            temporaire.replace(self._fichier_echec)

    def dernier_echec(self) -> dict[str, Any] | None:
        """Le dernier point non créé depuis le dernier point réussi, ou ``None``."""
        try:
            echec = json.loads(self._fichier_echec.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return echec if isinstance(echec, dict) else None

    def autoriser(self, empreintes: list[str], motif: str = "faux positif") -> int:
        """Ajoute des empreintes à ``.secrets-autorises`` ; rend le nombre d'ajouts.

        Seules des empreintes SHA-256 sont acceptées : la valeur elle-même n'est jamais
        demandée ni écrite.
        """
        propres = [e.strip().lower() for e in empreintes]
        invalides = [e for e in propres if not _EMPREINTE.fullmatch(e)]
        if invalides:
            raise ValueError(f"Empreinte SHA-256 invalide : {invalides[0][:80]}")
        fichier = self.chemin_depot / FICHIER_AUTORISATIONS
        connues = ScannerSecrets.pour_depot(self.chemin_depot).autorisees
        nouvelles = sorted(set(propres) - connues)
        if not nouvelles:
            return 0
        fichier.parent.mkdir(parents=True, exist_ok=True)
        existant = fichier.read_text(encoding="utf-8") if fichier.is_file() else ""
        if existant and not existant.endswith("\n"):
            existant += "\n"
        date = datetime.now(UTC).strftime("%Y-%m-%d")
        commentaire = re.sub(r"[\r\n#]+", " ", motif).strip()[:120] or "faux positif"
        lignes = "".join(f"{e}  # {commentaire}, {date}\n" for e in nouvelles)
        fichier.write_text(existant + lignes, encoding="utf-8")
        return len(nouvelles)

    def _precedent(self, depot: DepotGit) -> tuple[Manifeste | None, str | None]:
        """Manifeste et date du dernier point, s'ils décrivent bien la tête du dépôt."""
        dernier = self._dernier_point()
        tete = depot.tete()
        if dernier is None or tete is None or dernier.commit != tete:
            return None, None
        manifeste = Manifeste.lire(depot.chemin)
        if manifeste is None or dernier.exporte_jusqu_a is None:
            return None, None
        return manifeste, dernier.exporte_jusqu_a.strftime(FORMAT_HORODATAGE)

    def _creer(
        self,
        depot: DepotGit,
        nom: str,
        type_point: str,
        declencheur: str,
        pause: Pause | None,
        complet: bool,
        agent: str | None,
        carte: str | None,
        debut: float,
    ) -> ResultatPoint:
        precedent, depuis = (None, None) if complet else self._precedent(depot)
        instantanes = self.dossier.racine / "sauvegardes" / f"instantane-{os.getpid()}"
        shutil.rmtree(instantanes, ignore_errors=True)
        try:
            debut_pause = time.perf_counter()
            with (pause or contextlib.nullcontext)():
                exporte_jusqu_a = datetime.now(UTC)
                sources = self._instantanes(instantanes)
            duree_pause = (time.perf_counter() - debut_pause) * 1000

            plan = planifier(sources, precedent, depuis, complet=complet)
            date = datetime.now(UTC)
            etiquette = self._etiquette_libre(depot, nom_etiquette(date, nom))
            manifeste = Manifeste(
                estran=__version__,
                cree_le=date.strftime(FORMAT_HORODATAGE),
                machine=self.machine.en_dict(),
                point={
                    "nom": nom,
                    "type": type_point,
                    "declencheur": declencheur,
                    "etiquette": etiquette,
                },
                bases=plan.bases,
                fichiers=dict(plan.fichiers),
            )
            ecritures = self._preparer(depot, plan, manifeste)
            self._scanner(depot, ecritures)
            ecrits = self._ecrire(depot, ecritures)
            resume = _resume(ecrits, ecritures)
            message = f"Point de sauvegarde « {nom} » ({declencheur})\n\n{resume}\n"
            commit = depot.committer(self._chemins_a_indexer(depot, ecritures), message)
            depot.etiqueter(etiquette, message, commit)
        finally:
            shutil.rmtree(instantanes, ignore_errors=True)

        identifiant = self._inscrire(
            nom, type_point, declencheur, resume, commit, etiquette, exporte_jusqu_a, agent, carte
        )
        return ResultatPoint(
            id=identifiant,
            nom=nom,
            etiquette=etiquette,
            commit=commit,
            exporte_jusqu_a=exporte_jusqu_a,
            complet=precedent is None,
            fichiers_ecrits=len(ecrits),
            fichiers_supprimes=len(ecritures.suppressions),
            objets_ajoutes=len(ecritures.objets_nouveaux),
            objets_manquants=tuple(ecritures.objets_manquants),
            duree_pause_ms=duree_pause,
            duree_totale_ms=(time.perf_counter() - debut) * 1000,
            resume=resume,
        )

    def _etiquette_libre(self, depot: DepotGit, voulue: str) -> str:
        """Deux points du même nom dans la même seconde : suffixe ``-2``, ``-3``…"""
        prises = {p.etiquette for p in self._points()}
        etiquette, rang = voulue, 1
        while etiquette in prises or depot.etiquette_existe(etiquette):
            rang += 1
            etiquette = f"{voulue}-{rang}"
        return etiquette

    def _instantanes(self, dossier: Path) -> list[SourceBase]:
        sources = [
            SourceBase(
                PREFIXE_COMMUN,
                sauvegarder_a_chaud(self.dossier.commun_db, dossier / "commun.db"),
                "commun",
            )
        ]
        for nom in self.dossier.agents_existants():
            copie = sauvegarder_a_chaud(
                self.dossier.agent_db(nom), dossier / "agents" / f"{nom}.db"
            )
            sources.append(SourceBase(prefixe_agent(nom), copie, "agent"))
        return sources

    def _preparer(self, depot: DepotGit, plan: PlanExport, manifeste: Manifeste) -> _Ecritures:
        racine = depot.chemin
        ecritures = _Ecritures(suppressions=set(plan.suppressions))
        ecritures.texte.update(plan.ecritures)

        # Configuration sans secrets (les fichiers ne contiennent que des noms de secrets).
        attendus_config: set[str] = set()
        if self.dossier_config is not None and self.dossier_config.is_dir():
            for motif in MOTIF_CONFIG:
                for fichier in sorted(self.dossier_config.rglob(motif)):
                    if not fichier.is_file():
                        continue
                    rel = fichier.relative_to(self.dossier_config)
                    if any(part.startswith(".") for part in rel.parts):
                        continue
                    relatif = f"config/{rel.as_posix()}"
                    attendus_config.add(relatif)
                    ecritures.texte[relatif] = fichier.read_text(encoding="utf-8")
        ecritures.suppressions |= fichiers_sous(racine, "config") - attendus_config

        # Objets : un pointeur LFS par objet référencé, le contenu dans .git/lfs.
        attendus: dict[str, str] = {}
        taille_totale = 0
        for objet in sorted(plan.objets.values(), key=lambda o: o.empreinte):
            if not self.magasin.existe(objet.empreinte) and not depot.objet_lfs_present(
                objet.empreinte
            ):
                ecritures.objets_manquants.append(objet.empreinte)
                continue
            chemin = chemin_objet(objet.empreinte, objet.nature)
            attendus[chemin] = objet.empreinte
            taille_totale += objet.taille
            if not depot.objet_lfs_present(objet.empreinte):
                ecritures.objets_nouveaux[objet.empreinte] = (chemin, objet.taille)
        presents = fichiers_sous(racine, "assets") | fichiers_sous(racine, "archive")
        for chemin, empreinte in attendus.items():
            if chemin not in presents:
                taille = plan.objets[empreinte].taille
                ecritures.texte[chemin] = depot.pointeur(empreinte, taille)
        ecritures.suppressions |= presents - set(attendus)

        manifeste.objets = {"nombre": len(attendus), "taille": taille_totale}
        ecritures.texte[NOM_MANIFESTE] = manifeste.en_yaml()
        return ecritures

    def _scanner(self, depot: DepotGit, ecritures: _Ecritures) -> None:
        scanner = ScannerSecrets.pour_depot(depot.chemin)
        detections: list[Detection] = []
        for chemin, contenu in sorted(ecritures.texte.items()):
            if not chemin.startswith(("assets/", "archive/")):
                detections.extend(scanner.scanner(chemin, contenu))
        for empreinte, (chemin, taille) in sorted(ecritures.objets_nouveaux.items()):
            if taille <= TAILLE_MAX_SCAN and self.magasin.existe(empreinte):
                detections.extend(scanner.scanner_octets(chemin, self.magasin.lire(empreinte)))
        if detections:
            raise SecretsDetectes(detections)

    def _ecrire(self, depot: DepotGit, ecritures: _Ecritures) -> list[str]:
        """Écrit le plan ; renvoie les fichiers réellement créés ou modifiés."""
        for empreinte in sorted(ecritures.objets_nouveaux):
            with self.magasin.ouvrir(empreinte) as flux:
                obtenue = depot.deposer_lfs(flux)
            if obtenue != empreinte:
                raise ErreurDepot(f"Objet {empreinte} corrompu dans le magasin.")
        ecrits = []
        for chemin, contenu in sorted(ecritures.texte.items()):
            if ecrire_fichier(depot.chemin, chemin, contenu):
                ecrits.append(chemin)
        for chemin in sorted(ecritures.suppressions):
            supprimer_fichier(depot.chemin, chemin)
        return ecrits

    def _chemins_a_indexer(self, depot: DepotGit, ecritures: _Ecritures) -> set[str]:
        chemins = set(ecritures.texte) | ecritures.suppressions | {".gitattributes", ".gitignore"}
        racine = depot.chemin
        if (racine / ".secrets-autorises").is_file():
            chemins.add(".secrets-autorises")
        # Verrous d'instance : committés tels qu'ils sont, présents ou retirés.
        chemins |= {p.relative_to(racine).as_posix() for p in racine.glob(f"agents/*/{NOM_VERROU}")}
        # Tout fichier suivi qui a disparu de l'arbre de travail.
        chemins |= {c for c in depot.fichiers_suivis() if not (racine / c).exists()}
        return chemins

    def _inscrire(
        self,
        nom: str,
        type_point: str,
        declencheur: str,
        resume: str,
        commit: str,
        etiquette: str,
        exporte_jusqu_a: datetime,
        agent: str | None,
        carte: str | None,
    ) -> str:
        # Écriture brute : le crochet d'avant migration inscrit son point dans une base qui
        # n'a pas encore le dernier schéma.
        maintenant = datetime.now(UTC).strftime(FORMAT_HORODATAGE)
        valeurs: dict[str, object] = {
            "id": nouvel_ulid(),
            "cree_le": maintenant,
            "modifie_le": maintenant,
            "version_schema": VERSION_SCHEMA_COMMUN,
            "nom": nom,
            "type": type_point,
            "declencheur": declencheur,
            "resume": resume,
            "commit": commit,
            "etiquette": etiquette,
            "exporte_jusqu_a": exporte_jusqu_a.strftime(FORMAT_HORODATAGE),
            "agent": agent,
            "carte": carte,
        }
        with closing(sqlite3.connect(self.dossier.commun_db, timeout=30)) as connexion:
            presentes = brut.colonnes(connexion, "point_sauvegarde")
            if "agent" not in presentes:
                valeurs["version_schema"] = 1
            brut.inserer_lignes(
                connexion,
                "point_sauvegarde",
                [{k: v for k, v in valeurs.items() if k in presentes}],
            )
            connexion.commit()
        return str(valeurs["id"])

    # --- lecture -------------------------------------------------------------------------------

    def _points(self, limite: int | None = None, *, commites: bool = False) -> list[InfoPoint]:
        if not self.dossier.commun_db.is_file():
            return []
        with brut.connexion_lecture(self.dossier.commun_db) as connexion:
            if "point_sauvegarde" not in brut.tables(connexion):
                return []
            presentes = brut.colonnes(connexion, "point_sauvegarde")
            champs = [
                "id",
                "nom",
                "type",
                "declencheur",
                "cree_le",
                "etiquette",
                "commit",
                "resume",
                "exporte_jusqu_a",
            ]
            champs += [c for c in ("agent", "carte") if c in presentes]
            sql = (
                f"SELECT {', '.join(f'{chr(34)}{c}{chr(34)}' for c in champs)} "
                "FROM point_sauvegarde"
                + (' WHERE "commit" IS NOT NULL' if commites else "")
                + " ORDER BY cree_le DESC, id DESC"
                + (f" LIMIT {int(limite)}" if limite else "")
            )
            lignes = [dict(zip(champs, r, strict=True)) for r in connexion.execute(sql)]
        return [
            InfoPoint(
                id=str(ligne["id"]),
                nom=str(ligne["nom"]),
                type=str(ligne["type"]),
                declencheur=str(ligne["declencheur"]),
                cree_le=_date(ligne["cree_le"]),
                etiquette=ligne["etiquette"],
                commit=ligne["commit"],
                resume=str(ligne["resume"]),
                agent=ligne.get("agent"),
                carte=ligne.get("carte"),
                exporte_jusqu_a=(
                    _date(ligne["exporte_jusqu_a"]) if ligne["exporte_jusqu_a"] else None
                ),
            )
            for ligne in lignes
        ]

    def _dernier_point(self) -> InfoPoint | None:
        points = self._points(1, commites=True)
        return points[0] if points else None

    def lister(self) -> list[InfoPoint]:
        """Points inscrits, du plus récent au plus ancien."""
        return self._points()

    def comparer(self, avant: str, apres: str) -> list[Changement]:
        """Fichiers ajoutés, modifiés ou supprimés entre deux points (EF-SAV-04)."""
        depot = DepotGit.ouvrir(self.chemin_depot)
        try:
            return [
                c
                for c in depot.differences(depot.resoudre(avant), depot.resoudre(apres))
                if c.chemin != NOM_MANIFESTE
            ]
        finally:
            depot.fermer()

    # --- crochet avant migration ---------------------------------------------------------------

    def crochet_avant_migration(self, repli: CrochetAvant | None = None) -> CrochetAvant:
        """Crochet pour ``migrer`` : un point Git avant la première migration (EF-SAV-02).

        Un seul point par série de migrations : il est pris avant que la première base ne
        bouge, donc toutes les bases y sont dans leur état d'origine. Si le point échoue
        (secret détecté, disque plein…), ``repli`` (copie à chaud) protège quand même la
        migration.
        """
        fait: list[bool] = []

        def crochet(chemin: Path, revision: str) -> object:
            if fait:
                return None
            fait.append(True)
            try:
                return self.creer(
                    f"avant-migration-{revision}",
                    type="auto",
                    declencheur="avant_migration",
                )
            except Exception:
                fait.clear()
                if repli is None:
                    raise
                return repli(chemin, revision)

        return crochet


def _resume(ecrits: list[str], ecritures: _Ecritures) -> str:
    """Résumé des changements par catégorie, pour la liste des points (EF-SAV-04)."""
    categories: dict[str, int] = {}
    for chemin in [*ecrits, *ecritures.suppressions]:
        if chemin == NOM_MANIFESTE or chemin.startswith(("assets/", "archive/")):
            continue
        morceaux = chemin.split("/")
        if morceaux[0] == "agents" and len(morceaux) > 2:
            cle = f"{morceaux[1]} : {morceaux[2].removesuffix('.jsonl')}"
        else:
            cle = morceaux[0].removesuffix(".jsonl")
        categories[cle] = categories.get(cle, 0) + 1
    parties = [f"{cle} ({n})" for cle, n in sorted(categories.items())]
    if ecritures.objets_nouveaux:
        parties.append(f"objets ajoutés ({len(ecritures.objets_nouveaux)})")
    if ecritures.objets_manquants:
        parties.append(f"objets introuvables ({len(ecritures.objets_manquants)})")
    texte = ", ".join(parties) if parties else "aucun changement de données"
    return f"Fichiers changés : {texte}."


__all__ = [
    "DonneesAbsentes",
    "InfoPoint",
    "Pause",
    "PointEnCours",
    "PointsSauvegarde",
    "ResultatPoint",
    "SecretsDetectes",
    "nom_etiquette",
]
