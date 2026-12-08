"""Lecture et écriture brutes des bases SQLite, indépendantes des modèles SQLAlchemy.

L'export et l'import passent par ``sqlite3`` et par la structure réelle des tables plutôt que
par les modèles ORM : une base en retard de plusieurs migrations (point pris juste avant une
migration, export restauré par une version plus récente d'Estran) se lit et s'écrit telle
qu'elle est. Les dates sont déjà stockées en texte ISO 8601 UTC à largeur fixe (ADR 0002),
donc identiques en base et à l'export. Seules les colonnes déclarées ``JSON`` sont décodées,
pour que le dépôt montre des objets lisibles plutôt que du texte échappé.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

Ligne = dict[str, Any]

#: Taille des paquets d'identifiants passés à ``IN (…)`` (limite de variables de SQLite).
TAILLE_PAQUET = 500


@contextmanager
def connexion_lecture(chemin: Path) -> Iterator[sqlite3.Connection]:
    """Connexion en lecture seule à une base (instantané ou base vivante)."""
    uri = f"{chemin.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connexion:
        yield connexion


def tables(connexion: sqlite3.Connection) -> list[str]:
    requete = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    return sorted(r[0] for r in connexion.execute(requete))


def colonnes(connexion: sqlite3.Connection, table: str) -> dict[str, str]:
    """Nom → type déclaré (en majuscules), dans l'ordre de la table."""
    return {
        str(r[1]): str(r[2]).upper()
        for r in connexion.execute(f'PRAGMA table_info("{_nom(table)}")')
    }


def revision(connexion: sqlite3.Connection) -> str | None:
    if "alembic_version" not in tables(connexion):
        return None
    ligne = connexion.execute("SELECT version_num FROM alembic_version").fetchone()
    return None if ligne is None else str(ligne[0])


def _nom(table: str) -> str:
    if '"' in table:
        raise ValueError(f"Nom de table invalide : {table!r}")
    return table


def _decoder(valeur: Any, json_attendu: bool) -> Any:
    if isinstance(valeur, bytes):
        raise ValueError("Colonne binaire non exportable : le contenu va au magasin d'objets.")
    if isinstance(valeur, float) and valeur != valeur:
        raise ValueError("Valeur NaN non exportable.")
    if json_attendu and isinstance(valeur, str):
        return json.loads(valeur)
    return valeur


def lire_lignes(
    connexion: sqlite3.Connection, table: str, ids: Sequence[str] | None = None
) -> list[Ligne]:
    """Lignes de ``table`` (toutes, ou celles des ``ids``), décodées pour JSON."""
    types = colonnes(connexion, table)
    noms = list(types)
    selection = ", ".join(f'"{n}"' for n in noms)
    json_cols = [types[n] == "JSON" for n in noms]
    requetes: Iterable[tuple[str, Sequence[Any]]]
    if ids is None:
        requetes = [(f'SELECT {selection} FROM "{_nom(table)}"', ())]
    else:
        requetes = (
            (
                f'SELECT {selection} FROM "{_nom(table)}" WHERE id IN '
                f"({', '.join('?' * len(paquet))})",
                paquet,
            )
            for paquet in (ids[i : i + TAILLE_PAQUET] for i in range(0, len(ids), TAILLE_PAQUET))
        )
    resultat: list[Ligne] = []
    for sql, parametres in requetes:
        for brute in connexion.execute(sql, parametres):
            resultat.append(
                {n: _decoder(v, j) for n, v, j in zip(noms, brute, json_cols, strict=True)}
            )
    return resultat


def inserer_lignes(connexion: sqlite3.Connection, table: str, lignes: Iterable[Ligne]) -> int:
    """Insère des lignes exportées ; les colonnes inconnues de la table sont refusées."""
    types = colonnes(connexion, table)
    if not types:
        raise ValueError(f"Table absente de la base : {table}")
    nombre = 0
    for ligne in lignes:
        inconnues = set(ligne) - set(types)
        if inconnues:
            raise ValueError(f"Colonnes inconnues dans {table} : {sorted(inconnues)}")
        noms = sorted(ligne)
        valeurs = [
            json.dumps(ligne[n], ensure_ascii=False, sort_keys=True)
            if types[n] == "JSON" and ligne[n] is not None
            else ligne[n]
            for n in noms
        ]
        connexion.execute(
            f'INSERT INTO "{_nom(table)}" ({", ".join(f"{chr(34)}{n}{chr(34)}" for n in noms)}) '
            f"VALUES ({', '.join('?' * len(noms))})",
            valeurs,
        )
        nombre += 1
    return nombre
