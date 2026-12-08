"""``manifest.yaml`` : ce que contient un point de sauvegarde (section 5.4, EF-MIG-03, 04).

Le manifeste donne la version du format, la machine et la date d'origine, la révision de
schéma de chaque base, et pour chaque fichier exporté sa table, son nombre de lignes et son
empreinte SHA-256. La restauration s'en sert pour savoir quelles migrations appliquer et pour
contrôler l'intégrité de l'import ; l'export incrémental, pour savoir quels fichiers récrire.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

NOM_MANIFESTE = "manifest.yaml"

#: Version du format du dépôt d'état. À incrémenter si l'arborescence ou la forme des
#: fichiers change ; la restauration refuse un format plus récent qu'elle.
VERSION_FORMAT = 1


@dataclass(frozen=True)
class EntreeFichier:
    table: str
    lignes: int
    sha256: str

    def en_dict(self) -> dict[str, Any]:
        return {"table": self.table, "lignes": self.lignes, "sha256": self.sha256}


@dataclass(frozen=True)
class EntreeBase:
    """Une base exportée : ``commun`` ou ``agents/<agent>``."""

    type: str
    revision: str | None

    def en_dict(self) -> dict[str, Any]:
        return {"type": self.type, "revision": self.revision}


@dataclass
class Manifeste:
    format: int = VERSION_FORMAT
    estran: str = ""
    cree_le: str = ""
    machine: dict[str, str] = field(default_factory=dict)
    point: dict[str, str] = field(default_factory=dict)
    bases: dict[str, EntreeBase] = field(default_factory=dict)
    fichiers: dict[str, EntreeFichier] = field(default_factory=dict)
    objets: dict[str, int] = field(default_factory=dict)

    def en_yaml(self) -> str:
        donnees = {
            "format": self.format,
            "estran": self.estran,
            "cree_le": self.cree_le,
            "machine": dict(self.machine),
            "point": dict(self.point),
            "bases": {p: b.en_dict() for p, b in sorted(self.bases.items())},
            "objets": dict(self.objets),
            "fichiers": {c: f.en_dict() for c, f in sorted(self.fichiers.items())},
        }
        return yaml.safe_dump(donnees, allow_unicode=True, sort_keys=True, width=1000)

    @classmethod
    def depuis_yaml(cls, texte: str) -> Manifeste:
        donnees = yaml.safe_load(texte) or {}
        return cls(
            format=int(donnees.get("format", 0)),
            estran=str(donnees.get("estran", "")),
            cree_le=str(donnees.get("cree_le", "")),
            machine={str(k): str(v) for k, v in (donnees.get("machine") or {}).items()},
            point={str(k): str(v) for k, v in (donnees.get("point") or {}).items()},
            bases={
                str(p): EntreeBase(type=str(b["type"]), revision=b.get("revision"))
                for p, b in (donnees.get("bases") or {}).items()
            },
            fichiers={
                str(c): EntreeFichier(str(f["table"]), int(f["lignes"]), str(f["sha256"]))
                for c, f in (donnees.get("fichiers") or {}).items()
            },
            objets={str(k): int(v) for k, v in (donnees.get("objets") or {}).items()},
        )

    @classmethod
    def lire(cls, depot: Path) -> Manifeste | None:
        chemin = depot / NOM_MANIFESTE
        if not chemin.is_file():
            return None
        return cls.depuis_yaml(chemin.read_text(encoding="utf-8"))

    def fichiers_de(self, prefixe: str) -> dict[str, EntreeFichier]:
        debut = prefixe + "/"
        return {c: f for c, f in self.fichiers.items() if c.startswith(debut)}
