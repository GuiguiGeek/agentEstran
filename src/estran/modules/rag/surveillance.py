"""Surveillance des sources RAG d'un agent (lot 7, EF-RAG-03, EF-RAG-13).

Tâche de fond du processus d'agent. Toutes les minutes, elle relit ``sources.yaml`` (relu à
chaud) et réindexe chaque source de l'agent dont le dernier passage est plus ancien que son
intervalle : 5 minutes pour un dossier ou un dépôt, 60 pour une boîte e-mail, 1 440 (chaque
jour) pour un site web, ou ``intervalle_minutes`` de la source. L'indexation étant
incrémentale, un passage sans changement ne coûte que la comparaison des empreintes.

Avant tout, si le modèle d'embedding a changé, elle revectorise l'index en tâche de fond ;
l'ancien index reste actif jusqu'à la bascule (EF-RAG-13).

Une source en erreur (dossier démonté, serveur injoignable) est signalée et retentée au
passage suivant ; elle ne bloque ni les autres sources ni l'agent.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from estran.core.evenements import signaler
from estran.interfaces.types import StatutEvenement
from estran.modules.rag.sources import Source, charger, connecteur_pour

PAS_S = 60.0


@dataclass
class SurveillanceSources:
    agent: str
    dossier_agent: Path
    dossier_config: Path
    #: Moteur RAG de l'agent, ouvert au premier besoin.
    moteur: Callable[[], Any]
    lire_secret: Callable[[str], str | None] | None = None
    horloge: Callable[[], datetime] = lambda: datetime.now(UTC)
    #: Dernière erreur par source, pour le tableau de bord et les tests.
    erreurs: dict[str, str] = field(default_factory=dict)

    def sources(self) -> list[Source]:
        try:
            return [s for s in charger(self.dossier_config).sources if s.agent == self.agent]
        except Exception as exc:  # fichier en cours d'écriture ou invalide : au prochain pas
            signaler("rag.surveillance", statut=StatutEvenement.ERREUR, erreur=str(exc))
            return []

    def _dues(self, sources: list[Source], passages: dict[str, dict[str, Any]]) -> list[Source]:
        maintenant = self.horloge()
        dues = []
        for source in sources:
            passage = (passages.get(source.nom) or {}).get("passage")
            if passage is None or source.nom in self.erreurs:
                dues.append(source)
                continue
            dernier = datetime.fromisoformat(str(passage))
            if maintenant - dernier >= timedelta(minutes=source.intervalle):
                dues.append(source)
        return dues

    async def passage(self) -> dict[str, str]:
        """Un tour : revectorisation si besoin, puis sources dues. Rend un bilan par source."""
        sources = self.sources()
        if not sources:
            return {}
        moteur = self.moteur()
        bilan: dict[str, str] = {}
        if moteur.reconstruction_requise:
            nombre = await moteur.revectoriser()
            bilan["(embedding)"] = f"{nombre} portions revectorisées"
        for source in self._dues(sources, moteur.sources()):
            try:
                connecteur = connecteur_pour(source, self.dossier_agent, self.lire_secret)
                resultat = await moteur.indexer(source.nom, connecteur)
            except Exception as exc:
                self.erreurs[source.nom] = str(exc)
                bilan[source.nom] = f"erreur : {exc}"
                signaler(
                    "rag.surveillance", statut=StatutEvenement.ERREUR, source=source.nom,
                    erreur=str(exc),
                )  # fmt: skip
                continue
            self.erreurs.pop(source.nom, None)
            bilan[source.nom] = (
                f"{resultat.documents} documents, {resultat.portions_nouvelles} portions "
                f"nouvelles, {resultat.portions_supprimees} retirées"
            )
        return bilan

    async def executer(self, arret: asyncio.Event, pas_s: float = PAS_S) -> None:
        """Boucle de fond jusqu'à ``arret`` ; une erreur imprévue n'arrête pas la boucle."""
        while not arret.is_set():
            try:
                await self.passage()
            except Exception as exc:
                signaler("rag.surveillance", statut=StatutEvenement.ERREUR, erreur=str(exc))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(arret.wait(), timeout=pas_s)
