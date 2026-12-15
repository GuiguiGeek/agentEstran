"""ET-DON-02 : une base par agent plus commun.db, mode WAL, sauvegarde à chaud."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from estran.persistance import DossierDonnees, creer_moteur, sauvegarder_a_chaud
from estran.persistance.moteur import connecter_lecture_seule, verifier_integrite
from estran.persistance.schema.agent import Carte, Projet


def test_et_don_02_une_base_par_agent_et_une_commune(tmp_path: Path) -> None:
    from estran.persistance import initialiser

    d = DossierDonnees(tmp_path)
    initialiser(d, ["alpha", "beta"])
    assert d.commun_db.is_file()
    assert d.agents_existants() == ["alpha", "beta"]


def test_et_don_02_mode_wal_et_cles_etrangeres(dossier: DossierDonnees) -> None:
    moteur = creer_moteur(dossier.agent_db("principal"))
    try:
        with moteur.connect() as c:
            assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
    finally:
        moteur.dispose()


def test_cle_etrangere_controlee(session_agent: Session) -> None:
    session_agent.add(Carte(projet_id="inexistant", titre="orpheline"))
    with pytest.raises(IntegrityError):
        session_agent.commit()


def test_et_don_02_sauvegarde_a_chaud_pendant_une_ecriture(
    dossier: DossierDonnees, session_agent: Session, tmp_path: Path
) -> None:
    session_agent.add(Projet(nom="validee"))
    session_agent.commit()
    # Une transaction d'écriture reste ouverte pendant la copie.
    session_agent.add(Projet(nom="non validee"))
    session_agent.flush()

    copie = sauvegarder_a_chaud(dossier.agent_db("principal"), tmp_path / "copie.db")
    session_agent.rollback()

    assert verifier_integrite(copie)
    assert not copie.with_name("copie.db.partiel").exists()
    with closing(sqlite3.connect(copie)) as c:
        noms = [r[0] for r in c.execute("SELECT nom FROM projet")]
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert noms == ["validee"]


@pytest.mark.parametrize("nom", ["Données #1", "Taux 100%25", "avec espace"])
def test_lecture_seule_sur_un_chemin_a_caracteres_speciaux(tmp_path: Path, nom: str) -> None:
    """``#`` et ``%`` cassaient l'URI ``file:`` construite à la main."""
    chemin = tmp_path / nom / "base.db"
    chemin.parent.mkdir()
    with closing(sqlite3.connect(chemin)) as cnx:
        cnx.execute("CREATE TABLE t (x)")
        cnx.execute("INSERT INTO t VALUES (1)")
        cnx.commit()
    with closing(connecter_lecture_seule(chemin)) as cnx:
        assert cnx.execute("SELECT COUNT(*) FROM t").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            cnx.execute("INSERT INTO t VALUES (2)")


def test_aucune_uri_sqlite_construite_a_la_main() -> None:
    """Toute lecture seule passe par ``connecter_lecture_seule`` (URI échappée)."""
    racine = Path(__file__).resolve().parents[2] / "src" / "estran"
    fautifs = [
        str(f.relative_to(racine))
        for f in racine.rglob("*.py")
        if 'f"file:{' in f.read_text(encoding="utf-8")
    ]
    assert fautifs == []
