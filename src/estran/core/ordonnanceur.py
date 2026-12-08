"""Ordonnanceur des cartes (squelette, lot 1).

Prend la carte éligible de plus haute priorité (dépendances terminées, budget disponible)
et la verrouille par mise à jour conditionnelle en base (ET-BUS-07).
"""

from __future__ import annotations


class Ordonnanceur:
    """À implémenter au lot 1."""

    async def prochaine_carte(self) -> str | None:
        raise NotImplementedError("Ordonnanceur : prévu au lot 1.")
