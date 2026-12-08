"""Détecteur de non-progrès (ET-BCL-04, EF-HUM-09).

Deux signes qu'une boucle tourne à vide déclenchent le coupe-circuit :

- le même appel d'outil (même nom, mêmes paramètres) demandé ``repetitions_max`` fois dans la
  boucle : le modèle répète une action qui ne l'a pas fait avancer ;
- ``tours_max`` tours d'affilée sans élément nouveau : ni réponse ni résultat d'outil qui
  n'ait déjà été vu dans la boucle.

L'état est sérialisable : il voyage dans le point de reprise, si bien qu'un crash ne remet
pas les compteurs à zéro (sinon une boucle sans progrès qui plante tournerait sans fin).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


def signature_appel(nom: str, arguments: Any) -> str:
    """Empreinte stable d'un appel d'outil : nom et paramètres en JSON canonique."""
    canonique = json.dumps(
        arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(f"{nom}\x00{canonique}".encode()).hexdigest()


def empreinte_element(texte: str) -> str:
    """Empreinte d'un élément de tour, insensible aux espaces et à la casse."""
    normalise = " ".join(texte.split()).casefold()
    return hashlib.sha256(normalise.encode("utf-8")).hexdigest()


@dataclass
class DetecteurNonProgres:
    repetitions_max: int = 3
    tours_max: int = 5
    appels: dict[str, int] = field(default_factory=dict)
    vus: set[str] = field(default_factory=set)
    tours_sans_nouveau: int = 0

    def observer_appel(self, nom: str, arguments: Any) -> str | None:
        """À appeler avant d'exécuter un appel ; renvoie le motif du coupe-circuit, ou rien."""
        sig = signature_appel(nom, arguments)
        n = self.appels.get(sig, 0) + 1
        self.appels[sig] = n
        if n >= self.repetitions_max:
            return (
                f"l'outil « {nom} » a été demandé {n} fois avec les mêmes paramètres "
                f"(limite {self.repetitions_max})"
            )
        return None

    def observer_tour(self, elements: Iterable[str]) -> str | None:
        """À appeler en fin de tour avec la réponse et les résultats d'outils du tour."""
        nouveaux = {empreinte_element(e) for e in elements if e.strip()} - self.vus
        self.vus |= nouveaux
        self.tours_sans_nouveau = 0 if nouveaux else self.tours_sans_nouveau + 1
        if self.tours_sans_nouveau >= self.tours_max:
            return f"{self.tours_sans_nouveau} tours d'affilée sans élément nouveau"
        return None

    def etat(self) -> dict[str, Any]:
        return {
            "appels": dict(sorted(self.appels.items())),
            "vus": sorted(self.vus),
            "tours_sans_nouveau": self.tours_sans_nouveau,
        }

    def restaurer(self, etat: dict[str, Any]) -> None:
        self.appels = {str(k): int(v) for k, v in etat.get("appels", {}).items()}
        self.vus = set(etat.get("vus", []))
        self.tours_sans_nouveau = int(etat.get("tours_sans_nouveau", 0))
