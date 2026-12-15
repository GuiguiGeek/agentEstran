"""Emplacement du dossier de données et déplacement (ADR 0077).

- pointeur ``emplacement.txt`` du dossier par défaut, suivi par ``PlateformeLocale`` ;
- déplacement complet et vérifié, ancien dossier réduit au pointeur, retour au défaut ;
- refus sans rien toucher : cible non vide, cible dans la source, Estran en marche, copie
  interrompue ;
- demande notée puis exécutée au lancement suivant, ``estran donnees emplacement``.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest

from estran.cli import main
from estran.cli_emplacement import avant_lancement, code_de_sortie
from estran.modules.plateforme import PlateformeLocale
from estran.modules.plateforme import emplacement as em
from estran.modules.superviseur.verrou import VerrouSuperviseur


def _installation(racine: Path) -> Path:
    """Dossier de données plausible : config, bases SQLite, dépôt Git en lecture seule."""
    (racine / "config").mkdir(parents=True)
    (racine / "config" / "estran.yaml").write_text("version_format: 1\n", encoding="utf-8")
    with closing(sqlite3.connect(racine / "commun.db")) as cnx:
        cnx.execute("CREATE TABLE t (x INTEGER)")
        cnx.execute("INSERT INTO t VALUES (42)")
        cnx.commit()
    agent = racine / "agents" / "principal"
    agent.mkdir(parents=True)
    with closing(sqlite3.connect(agent / "agent.db")) as cnx:
        cnx.execute("CREATE TABLE souvenir (texte TEXT)")
        cnx.commit()
    objet = racine / "etat-estran" / ".git" / "objects" / "ab" / "cdef"
    objet.parent.mkdir(parents=True)
    objet.write_bytes(b"objet git")
    objet.chmod(stat.S_IREAD)
    (racine / "journaux").mkdir()
    (racine / "journaux" / "superviseur.log").write_text("ligne\n", encoding="utf-8")
    (racine / "bureau.jeton").write_text("jeton", encoding="utf-8")
    (racine / "interface.json").write_text("{}", encoding="utf-8")
    return racine


def _plateforme(tmp_path: Path) -> PlateformeLocale:
    return PlateformeLocale(systeme="linux", env={"HOME": str(tmp_path / "maison")})


# --- Pointeur ----------------------------------------------------------------------------------


def test_sans_pointeur_le_dossier_par_defaut(tmp_path: Path) -> None:
    p = _plateforme(tmp_path)
    attendu = tmp_path / "maison/.local/share/estran"
    assert p.dossier_donnees() == p.dossier_donnees_defaut() == attendu


def test_le_pointeur_designe_le_dossier_choisi(tmp_path: Path) -> None:
    p = _plateforme(tmp_path)
    em.ecrire_pointeur(p.dossier_donnees_defaut(), tmp_path / "disque" / "estran")
    assert p.dossier_donnees() == tmp_path / "disque" / "estran"
    assert "disque" in (p.dossier_donnees_defaut() / em.NOM_NOTE).read_text(encoding="utf-8")


def test_pointeur_ecrit_par_l_installateur_en_utf16(tmp_path: Path) -> None:
    """NSIS écrit en UTF-16 avec BOM (FileWriteUTF16LE)."""
    (tmp_path / em.NOM_POINTEUR).write_bytes("﻿/srv/données/estran\r\n".encode("utf-16-le"))
    assert em.lire_pointeur(tmp_path) == Path("/srv/données/estran")


def test_pointeur_relatif_ignore(tmp_path: Path) -> None:
    (tmp_path / em.NOM_POINTEUR).write_text("ailleurs\n", encoding="utf-8")
    assert em.lire_pointeur(tmp_path) is None


def test_un_ancien_dossier_courant_suit_le_pointeur(tmp_path: Path) -> None:
    nouveau = tmp_path / "nouveau"
    (nouveau / "config").mkdir(parents=True)
    em.ecrire_pointeur(tmp_path / "ancien", nouveau)
    assert em.suivre_pointeur(tmp_path / "ancien") == nouveau
    assert em.suivre_pointeur(nouveau) == nouveau


def test_normaliser_cible() -> None:
    assert em.normaliser_cible(" /mnt/disque/estran ") == Path("/mnt/disque/estran")
    with pytest.raises(ValueError, match="complet"):
        em.normaliser_cible("relatif/estran")
    with pytest.raises(ValueError):
        em.normaliser_cible("  ")


# --- Déplacement -------------------------------------------------------------------------------


def test_deplacement_complet_vers_un_autre_disque(tmp_path: Path) -> None:
    p = _plateforme(tmp_path)
    defaut = _installation(p.dossier_donnees_defaut())
    cible = tmp_path / "D" / "Estran"
    avancement: list[tuple[int, int]] = []

    r = em.deplacer(defaut, cible, defaut, progression=lambda o, t: avancement.append((o, t)))

    assert r.ok, r.message
    assert p.dossier_donnees() == cible
    assert r.fichiers == 5 and r.restes == []
    assert avancement[-1][0] == avancement[-1][1] == r.octets
    with closing(sqlite3.connect(cible / "commun.db")) as cnx:
        assert cnx.execute("SELECT x FROM t").fetchone() == (42,)
    assert (cible / "etat-estran/.git/objects/ab/cdef").read_bytes() == b"objet git"
    assert (cible / "config/estran.yaml").is_file()
    # Propres au processus en cours : jamais copiés.
    assert not (cible / "bureau.jeton").exists() and not (cible / "interface.json").exists()
    assert not (cible / em.MARQUEUR_COPIE).exists()
    # L'ancien dossier ne garde que le pointeur et la note (objets Git en lecture seule compris).
    assert sorted(x.name for x in defaut.iterdir()) == sorted([em.NOM_POINTEUR, em.NOM_NOTE])


def test_deplacement_puis_retour_au_dossier_par_defaut(tmp_path: Path) -> None:
    p = _plateforme(tmp_path)
    defaut = _installation(p.dossier_donnees_defaut())
    cible = tmp_path / "D" / "Estran"
    assert em.deplacer(defaut, cible, defaut).ok
    assert em.verifier_cible(cible, defaut, defaut).ok  # pointeur et note sont tolérés

    r = em.deplacer(cible, defaut, defaut)

    assert r.ok, r.message
    assert p.dossier_donnees() == defaut
    assert not (defaut / em.NOM_POINTEUR).exists()
    assert (defaut / "commun.db").is_file()
    # L'ancien emplacement renvoie vers le nouveau (service installé avec l'ancien dossier).
    assert em.lire_pointeur(cible) == defaut


def test_deplacement_d_un_disque_a_un_autre(tmp_path: Path) -> None:
    p = _plateforme(tmp_path)
    defaut = _installation(p.dossier_donnees_defaut())
    d, e = tmp_path / "D" / "Estran", tmp_path / "E" / "Estran"
    assert em.deplacer(defaut, d, defaut).ok
    assert em.deplacer(d, e, defaut).ok
    assert p.dossier_donnees() == e
    assert em.lire_pointeur(d) == e
    assert em.suivre_pointeur(defaut) == e


def test_cible_non_vide_refusee_sans_rien_toucher(tmp_path: Path) -> None:
    defaut = _installation(tmp_path / "defaut")
    cible = tmp_path / "occupe"
    cible.mkdir()
    (cible / "photo.jpg").write_bytes(b"x")
    r = em.deplacer(defaut, cible, defaut)
    assert not r.ok and "n'est pas vide" in r.message
    assert (defaut / "commun.db").is_file() and em.lire_pointeur(defaut) is None


@pytest.mark.parametrize("relatif", ["sous/dossier", "."])
def test_cible_dans_la_source_ou_identique_refusee(tmp_path: Path, relatif: str) -> None:
    defaut = _installation(tmp_path / "defaut")
    v = em.verifier_cible(defaut, (defaut / relatif).resolve(), defaut)
    assert not v.ok


def test_refus_si_estran_tourne(tmp_path: Path) -> None:
    defaut = _installation(tmp_path / "defaut")
    verrou = VerrouSuperviseur(defaut / "superviseur.lock")
    verrou.acquerir()
    try:
        r = em.deplacer(defaut, tmp_path / "D", defaut)
    finally:
        verrou.liberer()
    assert not r.ok and "tourne encore" in r.message
    assert not (tmp_path / "D").exists()


def test_copie_interrompue_rien_ne_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    defaut = _installation(tmp_path / "defaut")
    cible = tmp_path / "D" / "Estran"
    vraie_copie = shutil.copy2
    copies: list[object] = []

    def copie_qui_lache(depuis: object, vers: object) -> object:
        if len(copies) == 3:
            raise OSError("disque retiré")
        copies.append(depuis)
        return vraie_copie(depuis, vers)  # type: ignore[arg-type]

    monkeypatch.setattr(em.shutil, "copy2", copie_qui_lache)
    r = em.deplacer(defaut, cible, defaut)
    assert not r.ok and "disque retiré" in r.message
    assert not cible.exists()
    assert em.lire_pointeur(defaut) is None
    assert (defaut / "commun.db").is_file() and (defaut / "bureau.jeton").is_file()


def test_place_insuffisante(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    defaut = _installation(tmp_path / "defaut")
    monkeypatch.setattr(em, "place_libre", lambda chemin: 1024)
    v = em.verifier_cible(defaut, tmp_path / "D", defaut)
    assert not v.ok and "Place insuffisante" in v.erreurs[0]


# --- Demande au lancement suivant et ligne de commande -------------------------------------------


def test_demande_executee_au_lancement_suivant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = _plateforme(tmp_path)
    defaut = _installation(p.dossier_donnees_defaut())
    cible = tmp_path / "D" / "Estran"
    em.demander_deplacement(defaut, defaut, cible)
    assert code_de_sortie(0, p) == em.CODE_REDEMARRAGE
    # Le service tourne dans l'ancien dossier : on le suit après le déplacement.
    monkeypatch.chdir(defaut)

    r = avant_lancement(p)

    assert r is not None and r.ok, r and r.message
    assert Path.cwd() == cible
    assert em.demande_en_attente(defaut) is None
    assert code_de_sortie(0, p) == 0
    dernier = em.dernier_resultat(defaut)
    assert dernier is not None and dernier["ok"] and dernier["cible"] == str(cible)
    assert avant_lancement(p) is None  # plus rien à faire


def test_demande_perimee_ignoree(tmp_path: Path) -> None:
    p = _plateforme(tmp_path)
    defaut = _installation(p.dossier_donnees_defaut())
    em.demander_deplacement(defaut, tmp_path / "autre", tmp_path / "D")
    r = em.appliquer_demande(defaut, defaut)
    assert r is not None and not r.ok and "ne sont plus" in r.message
    assert (defaut / "commun.db").is_file() and em.demande_en_attente(defaut) is None


def test_cli_emplacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr("estran.modules.plateforme.detecter_systeme", lambda: "linux")
    defaut = _installation(tmp_path / "xdg" / "estran")
    cible = tmp_path / "D" / "estran"

    assert main(["donnees", "emplacement", "--json"]) == 0
    infos = json.loads(capsys.readouterr().out)
    assert infos["dossier"] == str(defaut) and not infos["choisi"]

    assert main(["donnees", "emplacement", "--deplacer", str(cible)]) == 0
    assert "Données déplacées" in capsys.readouterr().out
    assert PlateformeLocale(env=dict(os.environ)).dossier_donnees() == cible

    # Disque disparu : on oublie l'emplacement, sans rien supprimer.
    assert main(["donnees", "emplacement", "--oublier"]) == 0
    assert em.lire_pointeur(defaut) is None and (cible / "commun.db").is_file()


def test_cli_note_la_demande_si_estran_tourne(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr("estran.modules.plateforme.detecter_systeme", lambda: "linux")
    defaut = _installation(tmp_path / "xdg" / "estran")
    with VerrouSuperviseur(defaut / "superviseur.lock"):
        assert main(["donnees", "emplacement", "--deplacer", str(tmp_path / "D")]) == 0
    assert "prochain lancement" in capsys.readouterr().out
    assert em.demande_en_attente(defaut) is not None
    assert main(["donnees", "emplacement", "--annuler"]) == 0
    assert em.demande_en_attente(defaut) is None


def test_base_saine_chemin_avec_diese(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    dossier = tmp_path / "dossier #1"
    dossier.mkdir()
    base = dossier / "test.db"
    with closing(sqlite3.connect(base)) as cnx, cnx:
        cnx.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    assert em._base_saine(base) is True


@pytest.mark.parametrize(
    ("systeme", "attendu"),
    [("macos", ["open", "-R"]), ("linux", ["xdg-open"])],
)
def test_montrer_fichier_selon_le_systeme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, systeme: str, attendu: list[str]
) -> None:
    """ADR 0084 : le fichier sélectionné dans l'explorateur, ou son dossier sous Linux."""
    fichier = tmp_path / "rapport.md"
    fichier.write_text("x", encoding="utf-8")
    lances: list[list[str]] = []
    monkeypatch.setattr(em.subprocess, "Popen", lambda commande, **_: lances.append(commande))
    em.montrer_fichier(fichier, systeme)
    em.ouvrir_fichier(fichier, systeme)
    cible = str(fichier) if systeme == "macos" else str(tmp_path)
    assert lances[0] == [*attendu, cible]
    assert lances[1][-1] == str(fichier)
    with pytest.raises(FileNotFoundError):
        em.ouvrir_fichier(tmp_path / "absent.md", systeme)
