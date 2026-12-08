"""Sérialisation déterministe et incrémentale : la base de l'export vers le dépôt d'état.

L'export Git complet (arborescence de la section 5.4, dulwich, scanner de secrets, points de
sauvegarde) vit dans ``estran.persistance.sauvegarde`` (ADR 0012). Ce module en fournit les
fondations :

- ``ligne`` : une entité devient un dictionnaire JSON stable (dates UTC ISO 8601) ;
- ``json_canonique`` et ``jsonl_canonique`` : mêmes données, mêmes octets (ET-VER-01 : clés
  triées, UTF-8, fins de ligne LF, lignes triées par id) ;
- ``lignes_modifiees`` : seules les entités modifiées depuis une date (ET-SAV-02) ;
- ``ecrire_si_different`` : écriture atomique, et aucune écriture si le contenu est identique,
  pour que Git ne voie que les vrais changements.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.orm import DeclarativeBase, Session

from estran.persistance.schema.socle import FORMAT_HORODATAGE

Ligne = dict[str, Any]


def _valeur(valeur: Any) -> Any:
    if isinstance(valeur, datetime):
        if valeur.tzinfo is None:
            raise ValueError(f"Date sans fuseau horaire : {valeur!r}")
        return valeur.strftime(FORMAT_HORODATAGE)
    if isinstance(valeur, float) and valeur != valeur:  # NaN : non représentable en JSON
        raise ValueError("Valeur NaN non exportable.")
    return valeur


def ligne(entite: DeclarativeBase) -> Ligne:
    """Colonnes d'une entité, par nom de colonne, prêtes pour JSON."""
    mapper = inspect(type(entite))
    return {
        attribut.columns[0].name: _valeur(getattr(entite, attribut.key))
        for attribut in mapper.column_attrs
    }


def json_canonique(donnees: Any) -> str:
    """Document JSON lisible et stable, terminé par un saut de ligne."""
    return json.dumps(donnees, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def jsonl_canonique(lignes: Iterable[Mapping[str, Any]]) -> str:
    """JSON Lines trié par ``id`` : une entité par ligne, diff Git ligne à ligne."""
    triees = sorted(lignes, key=lambda item: str(item["id"]))
    return "".join(
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
        for item in triees
    )


def lignes[T: DeclarativeBase](session: Session, modele: type[T]) -> list[Ligne]:
    """Toutes les entités d'une table, triées par id."""
    requete = select(modele).order_by(modele.id)  # type: ignore[attr-defined]
    return [ligne(e) for e in session.scalars(requete)]


def lignes_modifiees[T: DeclarativeBase](
    session: Session, modele: type[T], depuis: datetime | None
) -> list[Ligne]:
    """Entités créées ou modifiées à partir de ``depuis`` inclus (toutes si ``None``).

    La borne est inclusive : sous Windows l'horloge avance par paliers d'environ 15 ms, et
    une modification faite dans le même palier que l'export précédent ne doit pas être
    perdue. Réexporter une entité inchangée est sans effet (``ecrire_si_different``).
    """
    requete = select(modele).order_by(modele.id)  # type: ignore[attr-defined]
    if depuis is not None:
        requete = requete.where(modele.modifie_le >= depuis)  # type: ignore[attr-defined]
    return [ligne(e) for e in session.scalars(requete)]


def ecrire_si_different(chemin: Path, contenu: str) -> bool:
    """Écrit ``contenu`` (UTF-8, LF) de façon atomique s'il diffère. Renvoie ``True`` si écrit."""
    octets = contenu.replace("\r\n", "\n").encode("utf-8")
    try:
        if chemin.read_bytes() == octets:
            return False
    except FileNotFoundError:
        pass
    chemin.parent.mkdir(parents=True, exist_ok=True)
    descripteur, nom = tempfile.mkstemp(dir=chemin.parent, prefix=f".{chemin.name}.")
    temporaire = Path(nom)
    try:
        with os.fdopen(descripteur, "wb") as sortie:
            sortie.write(octets)
            sortie.flush()
            os.fsync(sortie.fileno())
        temporaire.replace(chemin)
    finally:
        temporaire.unlink(missing_ok=True)
    return True
