"""ET-DON-03 : fichiers adressés par contenu (SHA-256), référencés depuis la base."""

import hashlib
import io
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from estran.persistance import DossierDonnees, MagasinObjets
from estran.persistance.objets import ObjetCorrompu, ObjetIntrouvable
from estran.persistance.schema.agent import Boucle, Carte, Objet, Projet, Tour
from estran.persistance.schema.socle import maintenant


def test_et_don_03_adresse_par_contenu(tmp_path: Path) -> None:
    magasin = MagasinObjets(tmp_path)
    contenu = "résultat d'outil".encode()
    e = magasin.deposer(contenu)
    assert e == hashlib.sha256(contenu).hexdigest()
    assert magasin.chemin(e) == tmp_path / "sha256" / e[:2] / e[2:]
    assert magasin.lire(e, verifier=True) == contenu


def test_un_contenu_n_est_stocke_qu_une_fois(tmp_path: Path) -> None:
    magasin = MagasinObjets(tmp_path)
    assert magasin.deposer(b"x") == magasin.deposer(b"x")
    assert list(magasin.lister()) == [hashlib.sha256(b"x").hexdigest()]


def test_flux_par_blocs_et_fichier(tmp_path: Path) -> None:
    magasin = MagasinObjets(tmp_path / "m")
    gros = b"0123456789" * 300_000
    source = tmp_path / "gros.bin"
    source.write_bytes(gros)
    e = magasin.deposer_fichier(source)
    assert e == magasin.deposer_flux(io.BytesIO(gros)) == hashlib.sha256(gros).hexdigest()
    assert magasin.verifier(e)
    assert not list((tmp_path / "m" / "sha256").glob(".depot-*"))


def test_corruption_detectee(tmp_path: Path) -> None:
    magasin = MagasinObjets(tmp_path)
    e = magasin.deposer(b"intact")
    magasin.chemin(e).write_bytes(b"abime")
    assert not magasin.verifier(e)
    with pytest.raises(ObjetCorrompu):
        magasin.lire(e, verifier=True)


def test_objet_absent_ou_empreinte_invalide(tmp_path: Path) -> None:
    magasin = MagasinObjets(tmp_path)
    with pytest.raises(ObjetIntrouvable):
        magasin.lire("0" * 64)
    with pytest.raises(ValueError):
        magasin.chemin("../../etc/passwd")


def test_et_don_03_la_base_ne_garde_que_l_empreinte(
    dossier: DossierDonnees, session_agent: Session
) -> None:
    magasin = MagasinObjets(dossier.objets)
    brut = b'[{"role": "user", "contenu": "bonjour"}]'
    e = magasin.deposer(brut)
    projet = Projet(nom="p")
    session_agent.add(projet)
    session_agent.flush()
    carte = Carte(projet_id=projet.id, titre="t")
    session_agent.add(carte)
    session_agent.flush()
    boucle = Boucle(carte_id=carte.id, debut=maintenant())
    session_agent.add_all([boucle, Objet(empreinte=e, taille=len(brut), nature="tour")])
    session_agent.flush()
    session_agent.add(Tour(boucle_id=boucle.id, rang=1, messages=e))
    session_agent.commit()

    tour = session_agent.query(Tour).one()
    assert magasin.lire(tour.messages or "") == brut

    session_agent.add(Tour(boucle_id=boucle.id, rang=2, messages="f" * 64))
    with pytest.raises(IntegrityError):
        session_agent.commit()
