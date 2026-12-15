"""Moteurs SQLite en mode WAL et sauvegarde à chaud (ET-DON-02).

Chaque connexion reçoit les mêmes réglages :

- ``journal_mode=WAL`` : lecteurs et écrivain ne se bloquent pas, et un crash ne corrompt pas
  la base ;
- ``synchronous=NORMAL`` : sûr en WAL, bien plus rapide que ``FULL`` (cartes SD du Pi) ;
- ``foreign_keys=ON`` : SQLite ne vérifie pas les clés étrangères sans cette option ;
- ``busy_timeout`` : attente courte au lieu d'une erreur immédiate si la base est occupée.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event

ATTENTE_VERROU_MS = 5000


def _regler_connexion(connexion: Any, _enregistrement: Any) -> None:
    curseur = connexion.cursor()
    try:
        curseur.execute("PRAGMA journal_mode=WAL")
        curseur.execute("PRAGMA synchronous=NORMAL")
        curseur.execute("PRAGMA foreign_keys=ON")
        curseur.execute(f"PRAGMA busy_timeout={ATTENTE_VERROU_MS}")
    finally:
        curseur.close()


def creer_moteur(chemin: Path, *, echo: bool = False) -> Engine:
    """Moteur SQLAlchemy sur le fichier ``chemin``, créé au besoin avec son dossier."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    moteur = create_engine(f"sqlite:///{chemin.as_posix()}", echo=echo)
    event.listen(moteur, "connect", _regler_connexion)
    return moteur


def sauvegarder_a_chaud(source: Path, destination: Path) -> Path:
    """Copie cohérente d'une base en cours d'utilisation, par l'API de sauvegarde SQLite.

    La copie est écrite à côté puis renommée : une destination présente est toujours une
    base complète. La copie est en mode ``DELETE`` (un seul fichier, sans ``-wal``).
    """
    if not source.is_file():
        raise FileNotFoundError(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporaire = destination.with_name(destination.name + ".partiel")
    temporaire.unlink(missing_ok=True)
    try:
        with (
            closing(sqlite3.connect(source, timeout=30)) as src,
            closing(sqlite3.connect(temporaire, timeout=30)) as dst,
        ):
            src.backup(dst, pages=100, sleep=0.05)
            dst.execute("PRAGMA journal_mode=DELETE")
            resultat = dst.execute("PRAGMA integrity_check").fetchone()
            if resultat is None or resultat[0] != "ok":
                raise sqlite3.DatabaseError(f"Copie de {source} corrompue : {resultat!r}")
        temporaire.replace(destination)
    except BaseException:
        temporaire.unlink(missing_ok=True)
        raise
    return destination


def verifier_integrite(chemin: Path) -> bool:
    """``PRAGMA integrity_check`` : utilisé avant une bascule lors d'une restauration."""
    with closing(sqlite3.connect(chemin)) as connexion:
        resultat = connexion.execute("PRAGMA integrity_check").fetchone()
    return resultat is not None and resultat[0] == "ok"


def connecter_lecture_seule(chemin: Path, **options: Any) -> sqlite3.Connection:
    """Connexion SQLite en lecture seule (``mode=ro``) sur ``chemin``.

    Passe par une URI ``file:`` correctement échappée (``Path.as_uri``) : un dossier dont le
    nom contient ``#``, ``?`` ou ``%`` (emplacement des données au choix, ADR 0077) ouvrirait
    sinon un autre fichier, ou aucun.
    """
    connexion: sqlite3.Connection = sqlite3.connect(
        f"{chemin.resolve().as_uri()}?mode=ro", uri=True, **options
    )
    return connexion
