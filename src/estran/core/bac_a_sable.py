"""Règles du bac à sable, indépendantes du mécanisme (EF-OUT-05, ET-SBX, ADR 0024).

Le choix du mécanisme suit l'ordre de la spécification technique (§ 10.2) : conteneur sans
privilèges (Podman, puis Docker), puis le repli de la plateforme (bubblewrap sous Linux et
Raspberry Pi, ``sandbox-exec`` sous macOS, bubblewrap dans WSL2 sous Windows), et en dernier
le mode restreint, qui n'isole pas vraiment et exige donc une approbation humaine pour chaque
exécution.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from estran.core.outils import LimitesBac
from estran.interfaces.erreurs import ErreurConfiguration

__all__ = [
    "ORDRE_PREFERENCE",
    "DemandeBac",
    "Mecanisme",
    "Montage",
    "choisir_mecanisme",
    "domaine_autorise",
    "lire_demande",
]


class Mecanisme(StrEnum):
    PODMAN = "podman"
    DOCKER = "docker"
    BUBBLEWRAP = "bubblewrap"
    SANDBOX_EXEC = "sandbox-exec"
    WSL = "wsl"
    RESTREINT = "restreint"

    @property
    def isolation_forte(self) -> bool:
        return self is not Mecanisme.RESTREINT


ORDRE_PREFERENCE: tuple[Mecanisme, ...] = (
    Mecanisme.PODMAN,
    Mecanisme.DOCKER,
    Mecanisme.BUBBLEWRAP,
    Mecanisme.SANDBOX_EXEC,
    Mecanisme.WSL,
    Mecanisme.RESTREINT,
)


def choisir_mecanisme(disponibles: Iterable[str], demande: str = "auto") -> Mecanisme:
    """Le mécanisme demandé s'il est disponible, sinon le meilleur (``auto``)."""
    presents = {Mecanisme(m) for m in disponibles if m in set(Mecanisme)}
    presents.add(Mecanisme.RESTREINT)
    if demande != "auto":
        voulu = Mecanisme(demande)
        if voulu not in presents:
            raise ErreurConfiguration(
                f"Bac à sable « {demande} » indisponible sur cette machine. Disponibles : "
                + ", ".join(m.value for m in ORDRE_PREFERENCE if m in presents)
                + ". Mettre « auto » ou installer le moteur (estran outils bac)."
            )
        return voulu
    return next(m for m in ORDRE_PREFERENCE if m in presents)


@dataclass(frozen=True)
class Montage:
    """Dossier de l'hôte visible dans le bac à ``/dossiers/<nom>``."""

    source: Path
    nom: str
    ecriture: bool = False

    @property
    def cible(self) -> str:
        return f"/dossiers/{self.nom}"


@dataclass(frozen=True)
class DemandeBac:
    """Paramètres de :meth:`BacASable.preparer`, lus depuis le dictionnaire du contrat."""

    limites: LimitesBac
    #: Dossier de travail persistant (monté en écriture à ``/travail``) ; absent, un dossier
    #: jetable est créé puis effacé par ``detruire``.
    travail: Path | None = None
    montages: tuple[Montage, ...] = ()
    #: Domaines joignables (liste blanche) ; vide = réseau coupé.
    reseau: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)


def lire_demande(parametres: Mapping[str, Any], defaut: LimitesBac) -> DemandeBac:
    """Dictionnaire du contrat ``BacASable.preparer`` vers :class:`DemandeBac`.

    Clés : celles de :class:`LimitesBac` (``duree_s``, ``memoire_mo``…), ``travail``,
    ``montages`` (``source``, ``nom``, ``ecriture``), ``reseau`` et ``env``.
    """
    champs = set(LimitesBac.model_fields)
    limites = defaut.model_copy(update={k: v for k, v in parametres.items() if k in champs})
    limites = LimitesBac.model_validate(limites.model_dump())
    montages = tuple(
        Montage(Path(m["source"]), str(m["nom"]), bool(m.get("ecriture", False)))
        for m in parametres.get("montages") or ()
    )
    noms = [m.nom for m in montages]
    if len(set(noms)) != len(noms) or "travail" in noms:
        raise ErreurConfiguration(f"Noms de montage en double ou réservés : {noms}.")
    travail = parametres.get("travail")
    return DemandeBac(
        limites=limites,
        travail=Path(travail) if travail else None,
        montages=montages,
        reseau=tuple(sorted({str(d).lower() for d in parametres.get("reseau") or ()})),
        env={str(k): str(v) for k, v in (parametres.get("env") or {}).items()},
    )


def domaine_autorise(hote: str, liste: Sequence[str]) -> bool:
    """``exemple.org`` autorise ce domaine seul ; ``*.exemple.org`` ses sous-domaines et lui."""
    hote = hote.lower().rstrip(".")
    for entree in liste:
        if entree.startswith("*."):
            base = entree[2:]
            if hote == base or hote.endswith("." + base):
                return True
        elif hote == entree:
            return True
    return False
