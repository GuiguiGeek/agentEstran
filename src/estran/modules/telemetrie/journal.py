"""Journaux de débogage d'Estran (ADR 0054).

Chaque processus (superviseur, agents, interface seule, passerelle des modèles) appelle
:func:`configurer_journalisation` au démarrage. Les journaux Python (``logging``) partent
alors vers trois destinations :

- la console (sortie d'erreur), en texte, comme avant ;
- un fichier texte tournant par processus, ``<données>/journaux/<processus>.log``, lisible
  même quand rien d'autre ne démarre ;
- la table ``journal`` de ``telemetrie.db``, par une file bornée et un fil d'écriture (comme
  le puits des spans : jamais de blocage, entrées écartées et comptées si la file déborde),
  pour la page « Débogage » et ``estran journaux``.

Chaque entrée porte le processus, l'agent, le projet, la carte et la trace en cours
(:func:`~estran.core.evenements.trace_courante`) : une erreur se relie à la cascade de spans
qui l'entoure. Messages et attributs sont masqués (ET-SEC-02) avant de quitter le processus.

Niveaux : ``TRACE`` (5) s'ajoute à ``DEBUG``, ``INFO``, ``WARNING``, ``ERROR`` et
``CRITICAL``. Ils se règlent par composant dans ``estran.yaml`` (section ``journal``), et à
chaud dans ``<données>/journaux/niveaux.json`` : l'interface et ``estran journaux niveau``
y écrivent des surcharges qui expirent, et chaque processus relit ce fichier toutes les
quelques secondes.
"""

from __future__ import annotations

import contextlib
import json
import logging
import queue
import re
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Any

from estran.core.config import NIVEAUX_JOURNAL, ConfigJournal, normaliser_niveau
from estran.core.evenements import attributs_contexte, bus, trace_courante

__all__ = [
    "DOSSIER_JOURNAUX",
    "FICHIER_NIVEAUX",
    "NIVEAUX_TIERS",
    "TRACE",
    "GestionnaireBase",
    "Journalisation",
    "Surcharge",
    "configurer_journalisation",
    "ecrire_surcharge",
    "lire_surcharges",
    "niveau_numerique",
    "nom_fichier_processus",
    "retirer_surcharge",
]

TRACE = 5
logging.addLevelName(TRACE, "TRACE")

DOSSIER_JOURNAUX = "journaux"
FICHIER_NIVEAUX = "niveaux.json"
FORMAT_INSTANT = "%Y-%m-%dT%H:%M:%S.%fZ"
#: Bibliothèques bavardes : leur niveau par défaut, sauf réglage explicite.
NIVEAUX_TIERS: Mapping[str, str] = {
    "LiteLLM": "WARNING",
    "litellm": "WARNING",
    "httpx": "WARNING",
    "httpcore": "WARNING",
    "urllib3": "WARNING",
    "uvicorn": "WARNING",
    "uvicorn.access": "WARNING",
    "alembic": "WARNING",
    "asyncio": "WARNING",
    "dulwich": "WARNING",
    "watchfiles": "WARNING",
    "multipart": "WARNING",
    "sentence_transformers": "WARNING",
    "mcp": "WARNING",
}
#: Intervalle de relecture de ``niveaux.json``.
INTERVALLE_NIVEAUX_S = 3.0
INTERVALLE_VIDAGE_S = 0.5
TAILLE_LOT = 200
INTERVALLE_PURGE_S = 3600.0
LONGUEUR_MESSAGE = 20_000
LONGUEUR_EXCEPTION = 50_000
LONGUEUR_CONTEXTE = 64
#: Attributs standard d'un ``LogRecord`` : tout le reste vient de ``extra=``.
_ATTRIBUTS_STANDARD = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()
    | {"message", "asctime", "processus", "agent", "projet", "carte", "id_trace", "id_span",
       "taskName"}
)  # fmt: skip


def niveau_numerique(nom: str | int) -> int:
    """``"warn"`` donne 30, ``"TRACE"`` 5, un entier passe tel quel."""
    if isinstance(nom, int):
        return nom
    normal = normaliser_niveau(nom)
    if normal not in NIVEAUX_JOURNAL:
        raise ValueError(f"Niveau inconnu : {nom!r} (attendu : {', '.join(NIVEAUX_JOURNAL)}).")
    return TRACE if normal == "TRACE" else int(logging.getLevelName(normal))


def nom_fichier_processus(processus: str) -> str:
    """``agent:principal`` donne ``agent-principal.log``."""
    propre = re.sub(r"[^A-Za-z0-9_.-]+", "-", processus).strip("-.") or "estran"
    return f"{propre}.log"


def _instant(horodatage: float) -> str:
    return datetime.fromtimestamp(horodatage, UTC).strftime(FORMAT_INSTANT)


def _court(valeur: Any) -> str | None:
    return None if valeur is None else str(valeur)[:LONGUEUR_CONTEXTE]


# --- Contexte ------------------------------------------------------------------------------


class FiltreContexte(logging.Filter):
    """Ajoute processus, agent, projet, carte et trace en cours à chaque entrée."""

    def __init__(self, processus: str, agent: str | None = None) -> None:
        super().__init__()
        self.processus = processus
        self.agent = agent

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "processus", None) is None:
            record.processus = self.processus
        contexte = attributs_contexte()
        for cle in ("agent", "projet", "carte"):
            if getattr(record, cle, None) is None:
                setattr(record, cle, contexte.get(cle))
        if record.agent is None:  # type: ignore[attr-defined]
            record.agent = self.agent
        if getattr(record, "id_trace", None) is None:
            courante = trace_courante()
            record.id_trace, record.id_span = courante if courante else (None, None)
        return True


class FormatTexte(logging.Formatter):
    """``2026-12-10 14:02:03,120 WARNING [agent:principal] estran.boucle : message``."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s [%(processus)s] %(name)s : %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        texte = super().format(record)
        suite = []
        if getattr(record, "carte", None):
            suite.append(f"carte={record.carte}")  # type: ignore[attr-defined]
        if getattr(record, "id_trace", None):
            suite.append(f"trace={record.id_trace}")  # type: ignore[attr-defined]
        if not suite:
            return texte
        premiere, _, reste = texte.partition("\n")
        return f"{premiere} ({' '.join(suite)})" + (f"\n{reste}" if reste else "")


# --- Base ----------------------------------------------------------------------------------


def _masquer(texte: str) -> str:
    try:
        return bus().masqueur.texte(texte)
    except Exception:
        return texte


def ligne_journal(record: logging.LogRecord) -> tuple[Any, ...]:
    """Ligne de la table ``journal`` pour une entrée (masquée)."""
    try:
        message = record.getMessage()
    except Exception as exc:  # arguments qui ne correspondent pas au format
        message = f"{record.msg!r} (formatage impossible : {exc})"
    exception = None
    if record.exc_info and record.exc_info[0] is not None:
        exception = logging.Formatter().formatException(record.exc_info)
    elif record.exc_text:
        exception = record.exc_text
    if record.stack_info:
        exception = f"{exception or ''}\n{record.stack_info}".strip()
    extra = {cle: valeur for cle, valeur in vars(record).items() if cle not in _ATTRIBUTS_STANDARD}
    attributs = json.dumps(
        bus().masqueur.valeur(extra) if extra else {}, ensure_ascii=False, default=str,
        sort_keys=True,
    )  # fmt: skip
    return (
        _instant(record.created),
        record.levelno,
        record.levelname,
        record.name[:128],
        str(getattr(record, "processus", "") or "")[:64],
        record.process,
        _court(getattr(record, "agent", None)),
        _court(getattr(record, "projet", None)),
        _court(getattr(record, "carte", None)),
        getattr(record, "id_trace", None),
        getattr(record, "id_span", None),
        _masquer(message[:LONGUEUR_MESSAGE]),
        _masquer(exception[:LONGUEUR_EXCEPTION]) if exception else None,
        f"{Path(record.pathname).name}:{record.lineno} ({record.funcName})"[:256],
        attributs,
    )


INSERTION = (
    "INSERT INTO journal (instant, niveau, nom_niveau, composant, processus, pid, agent, "
    "projet, carte, id_trace, id_span, message, exception, source, attributs) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


class GestionnaireBase(logging.Handler):
    """Écrit les entrées dans ``telemetrie.db`` par un fil dédié, sans jamais bloquer.

    Si la table n'existe pas (base pas encore migrée), le gestionnaire se coupe : les
    fichiers et la console restent. ``purger`` (un seul processus, le superviseur) supprime
    ce qui dépasse la rétention, toutes les heures.
    """

    def __init__(
        self,
        chemin: Path,
        *,
        taille_file: int = 10_000,
        retention_jours: int = 14,
        purger: bool = False,
        delai_indisponibilite_s: float = 10.0,
    ) -> None:
        super().__init__(TRACE)
        self.chemin = chemin
        self.retention = timedelta(days=retention_jours)
        self.purger = purger
        self._delai_indisponibilite_s = delai_indisponibilite_s
        self._file: queue.Queue[tuple[Any, ...] | None] = queue.Queue(maxsize=taille_file)
        self.ecartees = 0
        self.ecrites = 0
        self.actif = True
        self._fil = threading.Thread(target=self._ecrire, name="estran-journal", daemon=True)
        self._fil.start()

    def emit(self, record: logging.LogRecord) -> None:
        if not self.actif or record.name.startswith("estran.telemetrie.journal"):
            return
        # Construit immédiatement la ligne figée sans muter le LogRecord partagé.
        ligne = ligne_journal(record)
        try:
            self._file.put_nowait(ligne)
        except queue.Full:
            self.ecartees += 1

    def _ouvrir(self) -> sqlite3.Connection | None:
        if not self.chemin.is_file():
            return None
        cnx = sqlite3.connect(self.chemin, timeout=5, check_same_thread=False)
        cnx.execute("PRAGMA busy_timeout=5000")
        try:
            cnx.execute("SELECT 1 FROM journal LIMIT 0")
        except sqlite3.Error:
            cnx.close()
            return None
        return cnx

    def _ecrire(self) -> None:
        cnx: sqlite3.Connection | None = None
        derniere_purge = 0.0
        premier_echec: float | None = None
        while True:
            lot: list[tuple[Any, ...]] = []
            fin = False
            try:
                premier = self._file.get(timeout=INTERVALLE_VIDAGE_S)
            except queue.Empty:
                pass
            else:
                if premier is None:
                    fin = True
                else:
                    lot.append(premier)
                    while len(lot) < TAILLE_LOT:
                        try:
                            suivant = self._file.get_nowait()
                        except queue.Empty:
                            break
                        if suivant is None:
                            fin = True
                            break
                        lot.append(suivant)
            if lot or (self.purger and time.monotonic() - derniere_purge > INTERVALLE_PURGE_S):
                if cnx is None:
                    cnx = self._ouvrir()
                    if cnx is None:
                        maintenant = time.monotonic()
                        if premier_echec is None:
                            premier_echec = maintenant
                        if maintenant - premier_echec >= self._delai_indisponibilite_s:
                            self.actif = False
                            self._vider_sans_ecrire()
                            return
                        if not fin:
                            time.sleep(min(0.5, max(0.05, self._delai_indisponibilite_s / 10)))
                        lot = []
                    else:
                        premier_echec = None
                if cnx is not None:
                    try:
                        if lot:
                            with cnx:
                                cnx.executemany(INSERTION, lot)
                            self.ecrites += len(lot)
                        if self.purger and time.monotonic() - derniere_purge > INTERVALLE_PURGE_S:
                            derniere_purge = time.monotonic()
                            limite = (datetime.now(UTC) - self.retention).strftime(FORMAT_INSTANT)
                            with cnx:
                                cnx.execute("DELETE FROM journal WHERE instant < ?", (limite,))
                    except sqlite3.Error:
                        self.ecartees += len(lot)
            if fin:
                if cnx is not None:
                    cnx.close()
                return

    def _vider_sans_ecrire(self) -> None:
        with contextlib.suppress(queue.Empty):
            while True:
                self._file.get_nowait()

    def vider(self, delai: float = 5.0) -> None:
        """Attend que la file soit écrite (tests, arrêt)."""
        fin = time.monotonic() + delai
        while self.actif and not self._file.empty() and time.monotonic() < fin:
            time.sleep(0.05)
        time.sleep(0.05)

    def close(self) -> None:
        if self._fil.is_alive():
            with contextlib.suppress(queue.Full):
                self._file.put(None, timeout=2)
            self._fil.join(timeout=5)
        super().close()


# --- Niveaux à chaud -----------------------------------------------------------------------


@dataclass(frozen=True)
class Surcharge:
    """Niveau d'un composant changé à chaud, jusqu'à ``expire_le`` (UTC) s'il est donné."""

    composant: str
    niveau: str
    expire_le: datetime | None = None

    def expiree(self, maintenant: datetime | None = None) -> bool:
        return self.expire_le is not None and (maintenant or datetime.now(UTC)) >= self.expire_le

    def vers_dict(self) -> dict[str, Any]:
        return {
            "composant": self.composant,
            "niveau": self.niveau,
            "expire_le": self.expire_le.isoformat() if self.expire_le else None,
        }


def chemin_niveaux(racine: Path) -> Path:
    return racine / DOSSIER_JOURNAUX / FICHIER_NIVEAUX


def lire_surcharges(racine: Path) -> list[Surcharge]:
    """Surcharges en vigueur (les expirées sont ignorées) ; fichier illisible = aucune."""
    chemin = chemin_niveaux(racine)
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    resultat = []
    for element in brut.get("surcharges", []) if isinstance(brut, dict) else []:
        try:
            expire = element.get("expire_le")
            s = Surcharge(
                composant=str(element["composant"]),
                niveau=str(normaliser_niveau(element["niveau"])),
                expire_le=datetime.fromisoformat(expire) if expire else None,
            )
            niveau_numerique(s.niveau)
        except (KeyError, TypeError, ValueError):
            continue
        if not s.expiree():
            resultat.append(s)
    return resultat


def _ecrire_surcharges(racine: Path, surcharges: list[Surcharge]) -> None:
    chemin = chemin_niveaux(racine)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_suffix(".tmp")
    temporaire.write_text(
        json.dumps({"surcharges": [s.vers_dict() for s in surcharges]}, indent=2),
        encoding="utf-8",
    )
    temporaire.replace(chemin)


def ecrire_surcharge(racine: Path, composant: str, niveau: str, duree_min: int | None) -> Surcharge:
    """Pose (ou remplace) le niveau de ``composant`` ; ``""`` ou ``"*"`` vise tous les
    composants. ``duree_min=None`` : sans expiration."""
    composant = "" if composant.strip() in {"", "*"} else composant.strip()
    niveau = str(normaliser_niveau(niveau))
    niveau_numerique(niveau)
    expire = datetime.now(UTC) + timedelta(minutes=duree_min) if duree_min else None
    nouvelle = Surcharge(composant, niveau, expire)
    autres = [s for s in lire_surcharges(racine) if s.composant != composant]
    _ecrire_surcharges(racine, [*autres, nouvelle])
    return nouvelle


def retirer_surcharge(racine: Path, composant: str | None = None) -> int:
    """Retire la surcharge de ``composant`` (toutes si ``None``) ; rend le nombre retiré."""
    actuelles = lire_surcharges(racine)
    cible = None if composant is None else ("" if composant in {"", "*"} else composant)
    gardees = [s for s in actuelles if cible is not None and s.composant != cible]
    _ecrire_surcharges(racine, gardees)
    return len(actuelles) - len(gardees)


def niveaux_effectifs(
    config: ConfigJournal, surcharges: list[Surcharge]
) -> tuple[int, dict[str, int]]:
    """Niveau global et niveaux par composant : tiers < configuration < surcharges."""
    global_ = niveau_numerique(config.niveau.value)
    par_composant = {nom: niveau_numerique(n) for nom, n in NIVEAUX_TIERS.items()}
    par_composant.update({nom: niveau_numerique(n.value) for nom, n in config.niveaux.items()})
    for s in surcharges:
        if s.composant == "":
            global_ = niveau_numerique(s.niveau)
        else:
            par_composant[s.composant] = niveau_numerique(s.niveau)
    return global_, par_composant


# --- Configuration du processus ------------------------------------------------------------


@dataclass
class Journalisation:
    """Journalisation en place dans le processus ; :meth:`fermer` la retire."""

    racine: Path
    config: ConfigJournal
    processus: str
    gestionnaires: list[logging.Handler] = field(default_factory=list)
    base: GestionnaireBase | None = None
    fichier: Path | None = None
    _regles: set[str] = field(default_factory=set)
    _arret: threading.Event = field(default_factory=threading.Event)
    _fil: threading.Thread | None = None
    _signature: tuple[float, int] | None = None
    _anciens_crochets: tuple[Any, Any] | None = None

    def appliquer_niveaux(self) -> None:
        global_, par_composant = niveaux_effectifs(self.config, lire_surcharges(self.racine))
        racine = logging.getLogger()
        racine.setLevel(global_)
        logging.getLogger("estran").setLevel(logging.NOTSET)
        for nom in self._regles - par_composant.keys():
            logging.getLogger(nom).setLevel(logging.NOTSET)
        for nom, niveau in par_composant.items():
            logging.getLogger(nom).setLevel(niveau)
        self._regles = set(par_composant)

    def _surveiller(self) -> None:
        chemin = chemin_niveaux(self.racine)
        while not self._arret.wait(INTERVALLE_NIVEAUX_S):
            try:
                etat = chemin.stat()
                signature: tuple[float, int] | None = (etat.st_mtime, etat.st_size)
            except OSError:
                signature = None
            # Relu aussi à chaque minute pile : une surcharge peut expirer sans écriture.
            if signature != self._signature or int(time.time()) % 60 < INTERVALLE_NIVEAUX_S:
                self._signature = signature
                with contextlib.suppress(Exception):
                    self.appliquer_niveaux()

    def fermer(self) -> None:
        self._arret.set()
        if self._fil is not None:
            self._fil.join(timeout=INTERVALLE_NIVEAUX_S + 1)
        racine = logging.getLogger()
        for g in self.gestionnaires:
            racine.removeHandler(g)
            with contextlib.suppress(Exception):
                g.close()
        self.gestionnaires.clear()
        if self._anciens_crochets is not None:
            sys.excepthook, threading.excepthook = self._anciens_crochets
            self._anciens_crochets = None
        logging.captureWarnings(False)


def _crochets(journal: logging.Logger) -> tuple[Any, Any]:
    """Les exceptions non rattrapées finissent au journal (niveau CRITICAL) avant de tuer."""
    ancien_sys, ancien_fil = sys.excepthook, threading.excepthook

    def sys_hook(
        type_: type[BaseException], valeur: BaseException, pile: TracebackType | None
    ) -> None:
        if not issubclass(type_, KeyboardInterrupt):
            journal.critical("Exception non rattrapée : %s", valeur, exc_info=(type_, valeur, pile))
        ancien_sys(type_, valeur, pile)

    def fil_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is not SystemExit and args.exc_value is not None:
            nom = args.thread.name if args.thread else "?"
            journal.critical(
                "Exception non rattrapée dans le fil %s : %s", nom, args.exc_value,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )  # fmt: skip
        ancien_fil(args)

    sys.excepthook = sys_hook
    threading.excepthook = fil_hook
    return ancien_sys, ancien_fil


def configurer_journalisation(
    racine: Path,
    config: ConfigJournal,
    processus: str,
    *,
    agent: str | None = None,
    console: bool | None = None,
    fichier: bool | None = None,
    base: bool | None = None,
    purger: bool = False,
    surveiller: bool = True,
    nom_fichier: str | None = None,
) -> Journalisation:
    """Installe la journalisation du processus. ``console``, ``fichier`` et ``base`` valent
    par défaut ce que dit la configuration ; ``nom_fichier`` remplace ``<processus>.log``."""
    journal = Journalisation(racine=racine, config=config, processus=processus)
    filtre = FiltreContexte(processus, agent)
    racine_log = logging.getLogger()
    format_ = FormatTexte()
    # sys.stderr est absent sous pythonw (Windows, sans console).
    if (config.console if console is None else console) and sys.stderr is not None:
        journal.gestionnaires.append(logging.StreamHandler(sys.stderr))
    if config.fichiers.actif if fichier is None else fichier:
        dossier = racine / DOSSIER_JOURNAUX
        try:
            dossier.mkdir(parents=True, exist_ok=True)
            chemin = dossier / (nom_fichier or nom_fichier_processus(processus))
            texte = RotatingFileHandler(
                chemin, maxBytes=int(config.fichiers.taille_max_mo * 1_000_000),
                backupCount=config.fichiers.nombre, encoding="utf-8", delay=True,
            )  # fmt: skip
            journal.gestionnaires.append(texte)
            journal.fichier = chemin
        except OSError as exc:
            print(f"Journal fichier impossible dans {dossier} : {exc}", file=sys.stderr)
    for g in journal.gestionnaires:
        g.setFormatter(format_)
    if config.base if base is None else base:
        journal.base = GestionnaireBase(
            racine / "telemetrie.db", taille_file=config.taille_file,
            retention_jours=config.retention_jours, purger=purger,
        )  # fmt: skip
        journal.gestionnaires.append(journal.base)
    for g in journal.gestionnaires:
        g.addFilter(filtre)
        racine_log.addHandler(g)
    logging.captureWarnings(True)
    journal._anciens_crochets = _crochets(logging.getLogger("estran.erreurs"))
    journal.appliquer_niveaux()
    if surveiller:
        journal._fil = threading.Thread(
            target=journal._surveiller, name="estran-niveaux-journal", daemon=True
        )
        journal._fil.start()
    return journal


@contextlib.contextmanager
def journalisation(
    racine: Path, config: ConfigJournal, processus: str, **options: Any
) -> Iterator[Journalisation]:
    """:func:`configurer_journalisation` le temps d'un bloc."""
    j = configurer_journalisation(racine, config, processus, **options)
    try:
        yield j
    finally:
        j.fermer()


def gestionnaire_boucle_asyncio(
    journal: logging.Logger | None = None,
) -> Callable[[Any, dict[str, Any]], None]:
    """Gestionnaire d'exceptions d'une boucle asyncio qui passe par le journal (tâches
    oubliées dont l'exception n'a jamais été lue)."""
    cible = journal or logging.getLogger("estran.erreurs")

    def gerer(_boucle: Any, contexte: dict[str, Any]) -> None:
        exc = contexte.get("exception")
        message = contexte.get("message", "Erreur dans la boucle asyncio")
        if exc is not None:
            cible.error("%s : %s", message, exc, exc_info=(type(exc), exc, exc.__traceback__))
        else:
            cible.error("%s", message)

    return gerer
