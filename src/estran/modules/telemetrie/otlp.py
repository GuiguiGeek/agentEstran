"""Export OTLP/HTTP en JSON vers un outil d'observabilité externe (EF-MON-05, ADR 0039).

Un puits de plus sur le bus du superviseur, qui reçoit déjà les spans de tous les agents
(PuitsLiaison) : la base locale ``telemetrie.db`` reste la référence, l'export n'en est
qu'une copie. Comme pour SQLite, :meth:`recevoir` ne bloque jamais (file bornée ; au-delà,
les spans sont écartés et comptés) et un fil envoie des lots à intervalle régulier. Un lot
refusé ou un récepteur injoignable est abandonné (compté, journalisé une fois par panne) :
pas de reprise, pour ne jamais accumuler en mémoire sur un Raspberry Pi.

Format : https://opentelemetry.io/docs/specs/otlp/#json-protobuf-encoding (identifiants en
hexadécimal, horodatages en nanosecondes Unix sous forme de chaînes).
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx

from estran import __version__
from estran.core.config import ConfigOTLP
from estran.interfaces.types import Evenement, StatutEvenement

__all__ = ["PuitsOTLP", "StatistiquesOTLP", "en_tetes", "requete_otlp"]

journal = logging.getLogger("estran.telemetrie.otlp")

#: OTLP : SPAN_KIND_INTERNAL ; STATUS_CODE_OK / ERROR.
TYPE_INTERNE = 1
STATUT_OK = 1
STATUT_ERREUR = 2


@dataclass
class StatistiquesOTLP:
    envoyes: int = 0
    lots: int = 0
    echecs: int = 0
    ecartes: int = 0


def _valeur(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, str):
        return {"stringValue": v}
    if isinstance(v, list | tuple):
        return {"arrayValue": {"values": [_valeur(x) for x in v]}}
    if isinstance(v, Mapping):
        return {"kvlistValue": {"values": _attributs(v)}}
    return {"stringValue": str(v)}


def _attributs(valeurs: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"key": str(c), "value": _valeur(v)} for c, v in valeurs.items() if v is not None]


def _nanos(evenement: Evenement, fin: bool) -> str:
    instant = (evenement.fin or evenement.debut) if fin else evenement.debut
    return str(int(instant.timestamp() * 1_000_000) * 1000)


def requete_otlp(evenements: list[Evenement], nom_service: str) -> dict[str, Any]:
    """Corps ``ExportTraceServiceRequest`` en JSON pour un lot de spans."""
    spans = []
    for e in evenements:
        attributs = {"estran.module": e.module, **e.attributs}
        span: dict[str, Any] = {
            "traceId": e.id_trace,
            "spanId": e.id_span,
            "name": e.nom,
            "kind": TYPE_INTERNE,
            "startTimeUnixNano": _nanos(e, False),
            "endTimeUnixNano": _nanos(e, True),
            "attributes": _attributs(attributs),
            "status": {"code": STATUT_ERREUR if e.statut is StatutEvenement.ERREUR else STATUT_OK},
        }
        if e.id_parent:
            span["parentSpanId"] = e.id_parent
        spans.append(span)
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": _attributs(
                        {"service.name": nom_service, "service.version": __version__}
                    )
                },
                "scopeSpans": [
                    {"scope": {"name": "estran", "version": __version__}, "spans": spans}
                ],
            }
        ]
    }


def en_tetes(texte: str | None) -> dict[str, str]:
    """``"Authorization=Bearer x,X-Org=y"`` → dictionnaire (valeurs pouvant contenir ``=``)."""
    resultat: dict[str, str] = {}
    for morceau in (texte or "").split(","):
        nom, egal, valeur = morceau.partition("=")
        if egal and nom.strip():
            resultat[nom.strip()] = valeur.strip()
    return resultat


class PuitsOTLP:
    """Puits d'export OTLP/HTTP ; ``envoyer`` remplaçable pour les tests."""

    __contrats_implementes__: ClassVar[dict[str, str]] = {"PuitsEvenements": "0.2.0"}

    def __init__(
        self,
        config: ConfigOTLP,
        *,
        entetes: Mapping[str, str] | None = None,
        envoyer: Callable[[dict[str, Any]], None] | None = None,
        demarrer: bool = True,
    ) -> None:
        self.config = config
        self.stats = StatistiquesOTLP()
        self._file: queue.Queue[Evenement] = queue.Queue(maxsize=config.taille_file)
        self._arret = threading.Event()
        self._client: httpx.Client | None = None
        self._en_panne = False
        if envoyer is None:
            self._client = httpx.Client(
                timeout=config.delai_s,
                headers={"Content-Type": "application/json", **(entetes or {})},
            )
            url = config.url.rstrip("/") + "/v1/traces"
            client = self._client

            def envoyer(corps: dict[str, Any]) -> None:
                client.post(url, json=corps).raise_for_status()

        self._envoyer = envoyer
        self._fil: threading.Thread | None = None
        if demarrer:
            self._fil = threading.Thread(target=self._boucle, name="estran-otlp", daemon=True)
            self._fil.start()

    def recevoir(self, evenement: Evenement) -> None:
        try:
            self._file.put_nowait(evenement)
        except queue.Full:
            self.stats.ecartes += 1

    async def vider(self) -> None:
        import asyncio

        await asyncio.to_thread(self.vider_maintenant)

    def vider_maintenant(self) -> None:
        while not self._file.empty():
            lot: list[Evenement] = []
            while len(lot) < self.config.taille_lot:
                try:
                    lot.append(self._file.get_nowait())
                except queue.Empty:
                    break
            if lot:
                self._expedier(lot)

    def _expedier(self, lot: list[Evenement]) -> None:
        try:
            self._envoyer(requete_otlp(lot, self.config.nom_service))
        except Exception as exc:
            self.stats.echecs += 1
            if not self._en_panne:
                journal.warning("Export OTLP impossible (%s) : lots abandonnés.", exc)
                self._en_panne = True
            return
        if self._en_panne:
            journal.info("Export OTLP rétabli.")
            self._en_panne = False
        self.stats.lots += 1
        self.stats.envoyes += len(lot)

    def _boucle(self) -> None:
        while not self._arret.wait(self.config.intervalle_s):
            self.vider_maintenant()

    def fermer(self) -> None:
        self._arret.set()
        if self._fil is not None:
            self._fil.join(timeout=self.config.delai_s + 1)
        self.vider_maintenant()
        if self._client is not None:
            self._client.close()
