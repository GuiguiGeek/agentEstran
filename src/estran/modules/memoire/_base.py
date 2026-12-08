"""Outils communs aux magasins du lot 2 : sessions SQLAlchemy et pertinence textuelle."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from rapidfuzz import fuzz
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from estran.modules.rag.normalisation import normaliser_texte, termes
from estran.persistance.moteur import creer_moteur
from estran.persistance.schema.socle import maintenant

R = TypeVar("R")


class MagasinSQL:
    """Accès transactionnel à ``agent.db`` (déjà migrée), hors de la boucle d'événements."""

    def __init__(self, chemin: Path, *, horloge: Callable[[], datetime] = maintenant) -> None:
        self._moteur: Engine = creer_moteur(chemin)
        self._sessions = sessionmaker(bind=self._moteur, expire_on_commit=False)
        self._horloge = horloge

    def fermer(self) -> None:
        self._moteur.dispose()

    async def _executer(self, operation: Callable[..., R], *args: Any) -> R:
        return await asyncio.to_thread(self._dans_transaction, operation, *args)

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    def _dans_transaction(self, operation: Callable[..., R], *args: Any) -> R:
        with self._transaction() as session:
            return operation(session, *args)


def pertinence_texte(requete: str, texte: str) -> float:
    """Pertinence de 0 à 1 d'un texte pour une requête, tolérante aux fautes et aux accents.

    Pour chaque terme de la requête, la meilleure correspondance parmi les termes du texte :
    1 si identique, 0,8 si l'un contient l'autre (« ordonnanc » et « ordonnanceur »), sinon la
    similarité d'édition au-delà de 80 %, ramenée à 0,7 au plus. Moyenne sur les termes.
    """
    demandes = set(termes(requete)) or set(normaliser_texte(requete).split())
    if not demandes:
        return 0.0
    presents = set(termes(texte)) or set(normaliser_texte(texte).split())
    if not presents:
        return 0.0
    total = 0.0
    for terme in demandes:
        if terme in presents:
            total += 1.0
            continue
        meilleur = 0.0
        for autre in presents:
            if len(terme) >= 4 and len(autre) >= 4 and (terme in autre or autre in terme):
                meilleur = max(meilleur, 0.8)
                continue
            ratio = fuzz.ratio(terme, autre)
            if ratio >= 80:
                meilleur = max(meilleur, 0.7 * ratio / 100)
        total += meilleur
    return total / len(demandes)
