"""Puits SQLite : file bornée, vidage par lots en tâche de fond, agrégats et rétention.

Chemin d'un span (ET-OBS-02) :

1. :meth:`PuitsSQLite.recevoir` est appelé dans le fil de la boucle. Il ne fait que déposer
   le span dans une file mémoire bornée, sans jamais attendre :

   - file remplie au-delà du seuil (80 % par défaut) : échantillonnage, on garde un span
     ordinaire sur N ; les spans en erreur et les racines de trace sont toujours gardés ;
   - file pleine : le span est écarté et compté.

2. Un fil d'écriture dédié vide la file par lots (toutes les secondes, ou dès qu'un lot est
   plein) : une transaction par lot insère les spans et met à jour les agrégats par minute
   et par jour (ET-OBS-03). Les spans écartés sont comptés dans l'agrégat
   ``telemetrie.spans_ecartes`` pour rester visibles au tableau de bord.

3. Toutes les heures, la purge supprime ce qui dépasse la rétention (EF-MON-04).

Le fil d'écriture n'est pas asyncio : SQLite est bloquant, et un fil garde la boucle libre
même si le disque est lent (carte SD du Raspberry Pi).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import queue
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import Engine, delete, func, insert
from sqlalchemy.dialects.sqlite import insert as insert_sqlite

from estran.core.config import ConfigTelemetrie
from estran.core.evenements import (
    ESTRAN_COUT,
    GENAI_TOKENS_CACHE,
    GENAI_TOKENS_ENTREE,
    GENAI_TOKENS_SORTIE,
)
from estran.interfaces.types import Evenement, StatutEvenement
from estran.persistance.migration import Base, migrer
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.telemetrie import Metrique, SpanTelemetrie

PERIODE_MINUTE = "minute"
PERIODE_JOUR = "jour"
NOM_ECARTES = "telemetrie.spans_ecartes"
INTERVALLE_PURGE_S = 3600.0
LONGUEUR_CONTEXTE = 64
COLONNES_CONTEXTE = ("agent", "projet", "carte", "boucle", "tour")


def _maintenant() -> datetime:
    return datetime.now(UTC)


@dataclass
class StatistiquesPuits:
    """Compteurs depuis l'ouverture du puits."""

    recus: int = 0
    ecrits: int = 0
    ecartes_echantillonnage: int = 0
    ecartes_file_pleine: int = 0
    lots_en_echec: int = 0
    en_file: int = 0

    @property
    def ecartes(self) -> int:
        return self.ecartes_echantillonnage + self.ecartes_file_pleine


@dataclass(frozen=True)
class ResultatPurge:
    spans: int
    metriques_minute: int
    metriques_jour: int


@dataclass
class _Agregat:
    module: str
    nombre: int = 0
    duree_totale_ms: float = 0.0
    duree_max_ms: float = 0.0
    tokens_entree: int = 0
    tokens_sortie: int = 0
    tokens_cache: int = 0
    cout: float = 0.0
    cles: dict[str, Any] = field(default_factory=dict)


def _entier(valeur: Any) -> int:
    return valeur if isinstance(valeur, int) and not isinstance(valeur, bool) else 0


def _reel(valeur: Any) -> float:
    if isinstance(valeur, int | float) and not isinstance(valeur, bool):
        return float(valeur)
    return 0.0


def _contexte(valeur: Any) -> str | None:
    return None if valeur is None else str(valeur)[:LONGUEUR_CONTEXTE]


def ligne_span(evenement: Evenement) -> dict[str, Any]:
    """Ligne de la table ``span`` pour un événement."""
    attributs = evenement.attributs
    ligne: dict[str, Any] = {
        "id_span": evenement.id_span,
        "id_trace": evenement.id_trace,
        "id_parent": evenement.id_parent,
        "module": evenement.module,
        "nom": evenement.nom,
        "debut": evenement.debut,
        "fin": evenement.fin,
        "duree_ms": evenement.duree_ms,
        "statut": evenement.statut.value,
        "attributs": json.dumps(attributs, sort_keys=True, ensure_ascii=False, default=str),
    }
    for cle in COLONNES_CONTEXTE:
        ligne[cle] = _contexte(attributs.get(cle))
    return ligne


def debut_periode(instant: datetime, periode: str) -> datetime:
    instant = instant.astimezone(UTC)
    if periode == PERIODE_MINUTE:
        return instant.replace(second=0, microsecond=0)
    return instant.replace(hour=0, minute=0, second=0, microsecond=0)


def agreger(evenements: Iterable[Evenement]) -> list[dict[str, Any]]:
    """Agrégats par minute et par jour d'un lot, prêts pour l'insertion avec cumul."""
    agregats: dict[tuple[str, datetime, str, str, str], _Agregat] = {}
    for ev in evenements:
        agent = _contexte(ev.attributs.get("agent")) or ""
        duree = ev.duree_ms or 0.0
        for periode in (PERIODE_MINUTE, PERIODE_JOUR):
            cle = (periode, debut_periode(ev.debut, periode), agent, ev.nom, ev.statut.value)
            a = agregats.get(cle)
            if a is None:
                a = agregats[cle] = _Agregat(module=ev.module)
            a.nombre += 1
            a.duree_totale_ms += duree
            a.duree_max_ms = max(a.duree_max_ms, duree)
            a.tokens_entree += _entier(ev.attributs.get(GENAI_TOKENS_ENTREE))
            a.tokens_sortie += _entier(ev.attributs.get(GENAI_TOKENS_SORTIE))
            a.tokens_cache += _entier(ev.attributs.get(GENAI_TOKENS_CACHE))
            a.cout += _reel(ev.attributs.get(ESTRAN_COUT))
    return [
        {
            "periode": periode,
            "debut": debut,
            "agent": agent,
            "nom": nom,
            "statut": statut,
            "module": a.module,
            "nombre": a.nombre,
            "duree_totale_ms": a.duree_totale_ms,
            "duree_max_ms": a.duree_max_ms,
            "tokens_entree": a.tokens_entree,
            "tokens_sortie": a.tokens_sortie,
            "tokens_cache": a.tokens_cache,
            "cout": a.cout,
        }
        for (periode, debut, agent, nom, statut), a in agregats.items()
    ]


def _instruction_cumul() -> Any:
    """``INSERT … ON CONFLICT DO UPDATE`` qui additionne les agrégats d'un même créneau."""
    instruction = insert_sqlite(Metrique)
    nouveau = instruction.excluded
    t = Metrique.__table__.c
    return instruction.on_conflict_do_update(
        index_elements=["periode", "debut", "agent", "nom", "statut"],
        set_={
            "nombre": t.nombre + nouveau.nombre,
            "duree_totale_ms": t.duree_totale_ms + nouveau.duree_totale_ms,
            "duree_max_ms": func.max(t.duree_max_ms, nouveau.duree_max_ms),
            "tokens_entree": t.tokens_entree + nouveau.tokens_entree,
            "tokens_sortie": t.tokens_sortie + nouveau.tokens_sortie,
            "tokens_cache": t.tokens_cache + nouveau.tokens_cache,
            "cout": t.cout + nouveau.cout,
        },
    )


class PuitsSQLite:
    """Puits par défaut : ``telemetrie.db`` locale (ET-OBS-02, ET-OBS-03).

    La base est migrée à l'ouverture. Le fil d'écriture démarre avec le puits (sauf
    ``demarrer=False``, pour les tests qui vident à la main) ; :meth:`fermer` l'arrête après
    un dernier vidage.
    """

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(
        self,
        chemin: Path,
        config: ConfigTelemetrie | None = None,
        *,
        demarrer: bool = True,
        horloge: Callable[[], datetime] = _maintenant,
    ) -> None:
        self.chemin = chemin
        self.config = config or ConfigTelemetrie()
        self._horloge = horloge
        self._file: queue.Queue[Evenement] = queue.Queue(maxsize=self.config.taille_file)
        self._seuil = max(1, int(self.config.taille_file * self.config.seuil_echantillonnage))
        self._tirage = itertools.count()
        self._stats = StatistiquesPuits()
        self._ecartes_non_comptes = 0
        self._verrou_stats = threading.Lock()
        self._verrou_ecriture = threading.Lock()
        self._reveil = threading.Event()
        self._arret = threading.Event()
        self._derniere_purge = time.monotonic()

        migrer(chemin, Base.TELEMETRIE)
        self._moteur: Engine = creer_moteur(chemin)
        self._fil: threading.Thread | None = None
        if demarrer:
            self._fil = threading.Thread(
                target=self._boucle_ecriture, name="estran-telemetrie", daemon=True
            )
            self._fil.start()

    # --- Côté émetteur : jamais bloquant --------------------------------------------------

    def recevoir(self, evenement: Evenement) -> None:
        with self._verrou_stats:
            self._stats.recus += 1
            if self._a_echantillonner(evenement):
                self._stats.ecartes_echantillonnage += 1
                self._ecartes_non_comptes += 1
                return
        try:
            self._file.put_nowait(evenement)
        except queue.Full:
            with self._verrou_stats:
                self._stats.ecartes_file_pleine += 1
                self._ecartes_non_comptes += 1
            return
        if self._file.qsize() >= self.config.taille_lot:
            self._reveil.set()

    def _a_echantillonner(self, evenement: Evenement) -> bool:
        if self._file.qsize() < self._seuil:
            return False
        # Toujours gardés : les erreurs et les racines de trace (une boucle entière).
        if evenement.statut is not StatutEvenement.OK or evenement.id_parent is None:
            return False
        return next(self._tirage) % self.config.taux_echantillonnage != 0

    async def vider(self) -> None:
        await asyncio.to_thread(self.vider_maintenant)

    # --- Côté écriture : fil dédié --------------------------------------------------------

    def _boucle_ecriture(self) -> None:
        while not self._arret.is_set():
            self._reveil.wait(self.config.intervalle_vidage_s)
            self._reveil.clear()
            self.vider_maintenant()
            if time.monotonic() - self._derniere_purge >= INTERVALLE_PURGE_S:
                self._derniere_purge = time.monotonic()
                try:
                    self.purger()
                except Exception:
                    with self._verrou_stats:
                        self._stats.lots_en_echec += 1

    def vider_maintenant(self) -> int:
        """Écrit tout ce qui est en file, par lots ; rend le nombre de spans écrits."""
        ecrits = 0
        with self._verrou_ecriture:
            while True:
                lot = self._prendre_lot()
                with self._verrou_stats:
                    ecartes, self._ecartes_non_comptes = self._ecartes_non_comptes, 0
                if not lot and not ecartes:
                    return ecrits
                try:
                    self._ecrire(lot, ecartes)
                except Exception:
                    # Base verrouillée trop longtemps, disque plein… Le lot est perdu mais la
                    # boucle continue ; l'échec est compté et visible dans les statistiques.
                    with self._verrou_stats:
                        self._stats.lots_en_echec += 1
                    continue
                ecrits += len(lot)
                with self._verrou_stats:
                    self._stats.ecrits += len(lot)
                if not lot:
                    return ecrits

    def _prendre_lot(self) -> list[Evenement]:
        lot: list[Evenement] = []
        while len(lot) < self.config.taille_lot:
            try:
                lot.append(self._file.get_nowait())
            except queue.Empty:
                break
        return lot

    def _ecrire(self, lot: list[Evenement], ecartes: int) -> None:
        metriques = agreger(lot)
        if ecartes:
            instant = self._horloge()
            for periode in (PERIODE_MINUTE, PERIODE_JOUR):
                metriques.append(
                    {
                        "periode": periode,
                        "debut": debut_periode(instant, periode),
                        "agent": "",
                        "nom": NOM_ECARTES,
                        "statut": "ecarte",
                        "module": "telemetrie",
                        "nombre": ecartes,
                        "duree_totale_ms": 0.0,
                        "duree_max_ms": 0.0,
                        "tokens_entree": 0,
                        "tokens_sortie": 0,
                        "tokens_cache": 0,
                        "cout": 0.0,
                    }
                )
        with self._moteur.begin() as connexion:
            if lot:
                # Un identifiant déjà vu (réémission) est ignoré plutôt que de perdre le lot.
                connexion.execute(
                    insert(SpanTelemetrie).prefix_with("OR IGNORE"),
                    [ligne_span(ev) for ev in lot],
                )
            if metriques:
                connexion.execute(_instruction_cumul(), metriques)

    def purger(self) -> ResultatPurge:
        """Supprime spans et agrégats plus anciens que la rétention (EF-MON-04)."""
        instant = self._horloge()
        c = self.config
        with self._verrou_ecriture, self._moteur.begin() as connexion:
            spans = connexion.execute(
                delete(SpanTelemetrie).where(
                    SpanTelemetrie.debut < instant - timedelta(days=c.retention_spans_jours)
                )
            ).rowcount
            minutes = connexion.execute(
                delete(Metrique).where(
                    Metrique.periode == PERIODE_MINUTE,
                    Metrique.debut < instant - timedelta(days=c.retention_minutes_jours),
                )
            ).rowcount
            jours = connexion.execute(
                delete(Metrique).where(
                    Metrique.periode == PERIODE_JOUR,
                    Metrique.debut < instant - timedelta(days=c.retention_jours_jours),
                )
            ).rowcount
        return ResultatPurge(spans=spans, metriques_minute=minutes, metriques_jour=jours)

    # --- Cycle de vie ---------------------------------------------------------------------

    @property
    def statistiques(self) -> StatistiquesPuits:
        with self._verrou_stats:
            copie = StatistiquesPuits(**vars(self._stats))
        copie.en_file = self._file.qsize()
        return copie

    def fermer(self, delai_s: float = 5.0) -> None:
        """Arrête le fil d'écriture après un dernier vidage, puis libère la base."""
        self._arret.set()
        self._reveil.set()
        if self._fil is not None:
            self._fil.join(delai_s)
            self._fil = None
        self.vider_maintenant()
        self._moteur.dispose()
